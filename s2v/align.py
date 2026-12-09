"""Align provided lyric lines to audio using ASR word timings + dynamic programming."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import textutil


@dataclass
class Unit:
    text: str
    norm: str
    line: int
    pos: int
    end_pos: int
    weight: float = 1.0
    start: float | None = None
    end: float | None = None


@dataclass
class Line:
    text: str
    start: float = 0.0
    end: float = 0.0
    units: list[Unit] = field(default_factory=list)
    translation: str | None = None
    ruby: list[dict] = field(default_factory=list)


def build_units(lines: list[str], lang: str) -> list[Unit]:
    units: list[Unit] = []
    for li, line in enumerate(lines):
        for tok, a, b in textutil.tokenize_spans(line, lang):
            units.append(Unit(
                text=tok,
                norm=textutil.norm_token(tok),
                line=li,
                pos=a,
                end_pos=b,
                weight=textutil.unit_weight(tok, lang),
            ))
    return units


def _asr_units(words: list[dict], lang: str) -> list[Unit]:
    units: list[Unit] = []
    for w in words:
        text = (w.get("text") or "").strip()
        start, end = float(w["start"]), float(w["end"])
        if not text or end <= start:
            continue
        spans = textutil.tokenize_spans(text, lang)
        if not spans:
            continue
        weights = [textutil.unit_weight(tok, lang) for tok, _, _ in spans]
        total = sum(weights) or 1.0
        t = start
        for (tok, a, b), wt in zip(spans, weights):
            dur = (end - start) * wt / total
            units.append(Unit(
                text=tok,
                norm=textutil.norm_token(tok),
                line=-1,
                pos=a,
                end_pos=b,
                weight=wt,
                start=t,
                end=t + dur,
            ))
            t += dur
    return units


def _score(a: Unit, b: Unit, cache: dict[tuple[str, str], float]) -> float:
    if not a.norm or not b.norm:
        return -1.4
    key = (a.norm, b.norm)
    got = cache.get(key)
    if got is not None:
        return got
    x, y = a.norm, b.norm
    if x == y:
        val = 2.0
    elif len(x) == 1 and len(y) == 1:
        val = -1.4
    elif (len(x) >= 2 and x in y) or (len(y) >= 2 and y in x):
        val = 1.2
    else:
        r = difflib.SequenceMatcher(None, x, y).ratio()
        if r >= 0.75:
            val = 1.0
        elif r >= 0.5:
            val = 0.2
        else:
            val = -1.4
    cache[key] = val
    return val


def _dp_align(lyric: list[Unit], heard: list[Unit]) -> list[tuple[int, int]]:
    n, m = len(lyric), len(heard)
    if n == 0 or m == 0:
        return []
    gap = 1.0
    neg = -1e9
    dp = np.full((n + 1, m + 1), neg, dtype=np.float32)
    ptr = np.zeros((n + 1, m + 1), dtype=np.int8)
    dp[:, 0] = -gap * np.arange(n + 1)
    dp[0, :] = -gap * np.arange(m + 1)
    cache: dict[tuple[str, str], float] = {}

    for i in range(1, n + 1):
        ai = lyric[i - 1]
        prev = dp[i - 1]
        cur = dp[i]
        for j in range(1, m + 1):
            s = _score(ai, heard[j - 1], cache)
            diag = prev[j - 1] + s
            up = prev[j] - gap
            left = cur[j - 1] - gap
            if diag >= up and diag >= left:
                cur[j] = diag
                ptr[i, j] = 0
            elif up >= left:
                cur[j] = up
                ptr[i, j] = 1
            else:
                cur[j] = left
                ptr[i, j] = 2

    pairs: list[tuple[int, int]] = []
    i, j = n, m
    while i > 0 and j > 0:
        d = ptr[i, j]
        if d == 0:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif d == 1:
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    return pairs


def _fill_unit_times(units: list[Unit], heard: list[Unit], pairs: list[tuple[int, int]]) -> None:
    n = len(units)
    for li, hj in pairs:
        units[li].start = heard[hj].start
        units[li].end = heard[hj].end

    cum = np.concatenate([[0.0], np.cumsum([max(0.05, u.weight) for u in units])])
    known = [(cum[i], u.start) for i, u in enumerate(units) if u.start is not None]
    if not known:
        return
    xs = [k[0] for k in known]
    ys = [float(k[1]) for k in known]

    def at(i: int) -> float:
        c = float(cum[i])
        if c <= xs[0]:
            avg = (ys[0] / xs[0]) if xs[0] > 1e-6 else 0.35
            return max(0.0, ys[0] - (xs[0] - c) * avg)
        if c >= xs[-1]:
            return ys[-1] + (c - xs[-1]) * 0.35
        return float(np.interp(c, xs, ys))

    for i, u in enumerate(units):
        u.start = at(i)
        u.end = None

    for i in range(n - 1):
        units[i].end = max(units[i].start + 0.05, units[i + 1].start)
    last_end = units[-1].end
    if last_end is None or last_end <= units[-1].start:
        last_end = units[-1].start + 0.35
    units[-1].end = last_end


def _make_lines(texts: list[str], units: list[Unit]) -> list[Line]:
    by_line: dict[int, list[Unit]] = {}
    for u in units:
        by_line.setdefault(u.line, []).append(u)
    out: list[Line] = []
    for idx, text in enumerate(texts):
        us = by_line.get(idx, [])
        if not us:
            continue
        out.append(Line(
            text=text,
            start=max(0.0, us[0].start or 0.0),
            end=max((us[-1].end or 0.0), (us[0].start or 0.0) + 0.6),
            units=us,
        ))
    return out


def _fix_overlaps(lines: list[Line], min_dur: float = 1.0) -> None:
    for i, line in enumerate(lines):
        if line.end < line.start + min_dur:
            line.end = line.start + min_dur
    for i in range(len(lines) - 1):
        a, b = lines[i], lines[i + 1]
        if a.end + 0.03 > b.start:
            mid = (a.end + b.start) / 2.0
            a.end = max(a.start + 0.6, mid - 0.02)
            b.start = min(b.end - 0.6, mid + 0.02)
            if b.start < a.end:
                b.start = a.end + 0.02


def _distribute_units(line: Line) -> None:
    total_w = sum(max(0.05, u.weight) for u in line.units) or 1.0
    span = max(0.3, line.end - line.start)
    t = line.start
    for u in line.units:
        d = span * max(0.05, u.weight) / total_w
        u.start = t
        u.end = t + d
        t += d
    line.units[-1].end = max(line.units[-1].end, line.end)


def align_from_asr(
    texts: list[str],
    asr_words: list[dict],
    lang: str,
    audio_duration: float | None = None,
) -> list[Line]:
    units = build_units(texts, lang)
    heard = _asr_units(asr_words, lang)
    if not heard:
        raise RuntimeError("ASR produced no timestamps; cannot align")
    # Guard against hallucinated repetition.
    if len(heard) > len(units) * 5 + 100:
        heard = heard[: len(units) * 5 + 100]
    pairs = _dp_align(units, heard)
    _fill_unit_times(units, heard, pairs)
    lines = _make_lines(texts, units)
    _fix_overlaps(lines)
    if audio_duration:
        for line in lines:
            line.end = min(line.end, audio_duration - 0.05)
    return lines


def load_lrc(path: Path) -> list[tuple[float, str]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    tag = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")
    entries: list[tuple[float, str]] = []
    for raw in text.splitlines():
        matches = list(tag.finditer(raw))
        if not matches:
            continue
        content = raw[matches[-1].end():].strip()
        if not content or content.startswith(("[ar:", "[ti:", "[al:", "[by:", "[offset:")):
            continue
        for m in matches:
            mm, ss = int(m.group(1)), int(m.group(2))
            frac = m.group(3) or "0"
            if len(frac) == 1:
                cs = int(frac) * 10
            elif len(frac) == 2:
                cs = int(frac)
            else:
                cs = int(round(int(frac) / 10))
            entries.append((mm * 60 + ss + cs / 100.0, content))
    entries.sort(key=lambda x: x[0])
    return entries


def align_from_lrc(texts: list[str], entries: list[tuple[float, str]], lang: str) -> list[Line]:
    """Match lyric lines to LRC entries in order, then distribute units in each line."""
    matched: list[tuple[int, int]] = []
    j = 0
    for i, text in enumerate(texts):
        target = textutil.norm_token(text)
        best_j, best_r = -1, 0.0
        limit = min(len(entries), j + 30)
        for k in range(j, limit):
            cand = textutil.norm_token(entries[k][1])
            r = difflib.SequenceMatcher(None, target, cand).ratio()
            if r > best_r:
                best_r, best_j = r, k
        if best_r >= 0.35 and best_j >= 0:
            matched.append((i, best_j))
            j = best_j + 1

    times: dict[int, float] = {i: entries[k][0] for i, k in matched}
    lines: list[Line] = []
    for i, text in enumerate(texts):
        units = [
            Unit(text=tok, norm=textutil.norm_token(tok), line=i, pos=a, end_pos=b,
                 weight=textutil.unit_weight(tok, lang))
            for tok, a, b in textutil.tokenize_spans(text, lang)
        ]
        if not units:
            continue
        lines.append(Line(text=text, start=times.get(i, -1.0), units=units))

    # Interpolate line starts that were not matched.
    known_idx = [k for k, line in enumerate(lines) if line.start >= 0]
    if not known_idx:
        return []
    for k, line in enumerate(lines):
        if line.start >= 0:
            continue
        prev = [p for p in known_idx if p < k]
        nxt = [p for p in known_idx if p > k]
        if prev and nxt:
            a, b = prev[-1], nxt[0]
            ratio = (k - a) / (b - a)
            line.start = lines[a].start + (lines[b].start - lines[a].start) * ratio
        elif prev:
            line.start = lines[prev[-1]].start + (k - prev[-1]) * 3.0
        else:
            line.start = max(0.0, lines[nxt[0]].start - (nxt[0] - k) * 3.0)

    for k, line in enumerate(lines):
        if k + 1 < len(lines) and lines[k + 1].start > line.start:
            line.end = lines[k + 1].start - 0.08
        else:
            line.end = line.start + max(5.0, len(line.text) * 0.35)
        line.end = max(line.start + 0.8, line.end)
        _distribute_units(line)
    return lines


def align_from_lrc_entries(
    entries: list[tuple[float, str]], lang: str, duration: float
) -> list[Line]:
    """Use the LRC itself as the source of truth.

    A synced LRC from a music platform already carries the singer's real line
    starts.  Splitting the text is safer than trying to map a differently
    line-broken .txt onto it (repeated lines and Hokkien/Taiwanese phrases make
    that mapping ambiguous).  For Chinese/Japanese, a line that contains two
    space-separated phrases is split into two display lines and the time until
    the next LRC line is shared between them.
    """
    try:
        import zhconv  # optional, simplifies traditional LRC text
    except Exception:
        zhconv = None

    chunks: list[tuple[float, float, str]] = []
    for idx, (start, raw) in enumerate(entries):
        text = raw.strip()
        if not text:
            continue
        if lang == "zh" and zhconv is not None:
            try:
                text = zhconv.convert(text, "zh-cn")
            except Exception:
                pass
        nxt = entries[idx + 1][0] if idx + 1 < len(entries) else duration
        gap = max(0.0, nxt - start)
        parts = text.split()
        chars = len(text.replace(" ", ""))
        if lang in ("zh", "ja") and 1 < len(parts) <= 4 and all(len(p) >= 2 for p in parts):
            # Compact phrases ("等等等等 等等等等") fill the whole gap; a long
            # instrumental gap after a phrase must not stretch the last line.
            span = gap if gap <= 12.0 else max(2.0, chars * 0.55 + 0.8)
            span = max(span, 0.9 * len(parts))
            weights = [max(2, len(p)) for p in parts]
            total = float(sum(weights)) or 1.0
            cursor = start
            for part, weight in zip(parts, weights):
                d = span * weight / total
                chunks.append((cursor, min(nxt, cursor + d), part))
                cursor += d
        else:
            span = min(gap, max(2.0, chars * 0.55 + 0.8))
            chunks.append((start, min(nxt, start + max(0.8, span)), text))

    lines: list[Line] = []
    for i, (start, end, text) in enumerate(chunks):
        if i + 1 < len(chunks) and chunks[i + 1][0] > start:
            end = min(end, chunks[i + 1][0] - 0.05)
        if end - start < 0.6:
            end = start + 0.6
        units = build_units([text], lang)
        for u in units:
            u.line = i
        line = Line(text=text, start=start, end=end, units=units)
        _distribute_units(line)
        lines.append(line)
    return lines


def _rms_envelope(path: Path, hop: float = 0.02) -> tuple[np.ndarray, float]:
    import soundfile as sf
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    step = max(1, int(hop * sr))
    frames = len(mono) // step
    if frames < 3:
        return np.zeros(1, dtype=np.float32), hop
    blocks = mono[: frames * step].reshape(frames, step)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    peak = float(np.percentile(rms, 97)) or 1.0
    rms = np.clip(rms / peak, 0.0, 1.0)
    # light smoothing
    kernel = np.ones(3, dtype=np.float32) / 3.0
    rms = np.convolve(rms, kernel, mode="same")
    return rms.astype(np.float32), hop


def snap_to_vocals(lines: list[Line], vocals_path: Path) -> None:
    """Nudge line starts/ends onto nearby vocal energy (conservative)."""
    try:
        rms, hop = _rms_envelope(vocals_path)
    except Exception:
        return
    total = len(rms) * hop

    for line in lines:
        # --- start ---
        a = max(0, int((line.start - 0.45) / hop))
        b = min(len(rms), int((line.start + 0.22) / hop) + 1)
        if b - a >= 5:
            seg = rms[a:b]
            peak = float(np.max(seg))
            if peak > 0.08:
                thr = max(0.05, 0.30 * peak)
                above = seg > thr
                idx = None
                for k in range(0, len(above) - 1):
                    if above[k] and above[k + 1]:
                        idx = k
                        break
                if idx is not None and idx > 1:
                    new_start = (a + idx) * hop - 0.04
                    if -0.45 <= new_start - line.start <= 0.18:
                        line.start = max(0.0, new_start)
        # --- end ---
        a = max(0, int((line.end - 0.15) / hop))
        b = min(len(rms), int((line.end + 0.45) / hop) + 1)
        if b - a >= 4:
            seg = rms[a:b]
            peak = float(np.max(seg))
            if peak > 0.08:
                thr = max(0.04, 0.25 * peak)
                above = np.where(seg > thr)[0]
                if len(above):
                    new_end = (a + int(above[-1])) * hop + 0.12
                    if -0.15 <= new_end - line.end <= 0.40:
                        line.end = min(total, new_end)

        if line.end < line.start + 0.5:
            line.end = line.start + 0.5
        for u in line.units:
            u.start = min(max(u.start or line.start, line.start), line.end)
            u.end = min(max(u.end or u.start, u.start + 0.03), line.end)
        if line.units:
            line.units[0].start = line.start
            line.units[-1].end = max(line.units[-1].end, line.end - 0.05)
    _fix_overlaps(lines)


def distribute_evenly(texts: list[str], lang: str, duration: float) -> list[Line]:
    """Last-resort layout when no timestamps are available at all."""
    if duration <= 0:
        duration = max(4.0, 2.6 * len(texts))
    lead, tail = 0.45, 0.8
    usable = max(1.0, duration - lead - tail)
    weights = [max(0.6, len(textutil.norm_token(t)) ** 0.85) for t in texts]
    total = sum(weights) or 1.0
    t = lead
    lines: list[Line] = []
    for text, w in zip(texts, weights):
        span = usable * w / total
        units = [
            Unit(text=tok, norm=textutil.norm_token(tok), line=len(lines), pos=a, end_pos=b,
                 weight=textutil.unit_weight(tok, lang))
            for tok, a, b in textutil.tokenize_spans(text, lang)
        ]
        line = Line(text=text, start=t, end=t + span * 0.94, units=units)
        _distribute_units(line)
        lines.append(line)
        t += span
    return lines
