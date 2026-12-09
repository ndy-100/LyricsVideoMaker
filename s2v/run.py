"""One-command pipeline: song + plain lyrics -> subtitled lyric video.

    python -m s2v.run song.wav -l lyrics.txt --bg bg.jpg

Steps are cached inside the work directory, so re-running after changing the
background or the styling is cheap.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import warnings
from pathlib import Path

# The user-site requests install on this machine ships mismatched urllib3/chardet
# versions and prints a warning on every import; it does not affect the API call.
warnings.filterwarnings("ignore", message=".*urllib3.*")

from . import align, asr, assgen, lyrics as lyrics_db, render, textutil, translate


def _words_to_segments(words: list[dict], max_gap: float = 0.9, max_words: int = 14) -> list[dict]:
    """Group ASR words into phrase-like segments for lyric-align's matcher."""
    segments: list[dict] = []
    current: list[dict] = []

    def flush() -> None:
        if not current:
            return
        text = "".join(w.get("text", "").strip() for w in current).strip()
        if text:
            segments.append({
                "start": float(current[0]["start"]),
                "end": float(current[-1]["end"]),
                "text": text,
                "words": [
                    {"start": float(w["start"]), "end": float(w["end"]),
                     "word": w.get("text", "").strip()}
                    for w in current
                ],
            })
        current.clear()

    for word in words:
        if not word.get("text", "").strip():
            continue
        if current and (float(word["start"]) - float(current[-1]["end"]) > max_gap
                        or len(current) >= max_words):
            flush()
        current.append(word)
    flush()
    return segments


def lyric_align_entries(words: list[dict], lyrics_path: Path | None, lang: str,
                        work: Path) -> list[tuple[float, str]] | None:
    """Use lyric-align's character matcher with ASR words we already decoded.

    lyric-align normally decodes audio itself; on this machine its faster-whisper
    path trips a PyAV `metadata_errors` incompatibility. Feeding `--segments`
    skips its decoder while keeping the part that matters: anchoring the known
    lyrics onto ASR timings by character similarity.
    """
    if lyrics_path is None:
        return None
    exe = Path(sys.executable).with_name("lyric-align.exe")
    if not exe.exists():
        found = shutil.which("lyric-align")
        if not found:
            return None
        exe = Path(found)
    segments = _words_to_segments(words)
    if not segments:
        return None
    seg_file = work / "lyric_align_segments.json"
    lrc_file = work / "lyric_align.lrc"
    seg_file.write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    cmd = [str(exe), "--segments", str(seg_file), str(lyrics_path),
           "--language", lang, "--interpolate", "-f", "lrc", "-o", str(lrc_file)]
    try:
        subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=180, env=env, cwd=str(work))
    except (OSError, subprocess.SubprocessError):
        return None
    if not lrc_file.exists():
        return None
    entries = align.load_lrc(lrc_file)
    return entries or None


def log(msg: str) -> None:
    print(msg, flush=True)


def ffprobe_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=60,
        ).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def load_lyrics(path: Path) -> list[str]:
    lines = textutil.split_lyric_lines(path.read_text(encoding="utf-8-sig"))
    if not lines:
        raise SystemExit(f"no lyric lines found in {path}")
    return lines


def separate_vocals(song: Path, work: Path, force: bool) -> Path:
    out = work / "vocals.wav"
    fresh = out.exists() and out.stat().st_mtime >= song.stat().st_mtime
    if fresh and out.stat().st_size > 1000 and not force:
        log(f"  reusing {out}")
        return out
    sep = work / "separated"
    cmd = [sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs",
           "-o", str(sep), "--device", "cpu", str(song)]
    log("  running demucs (htdemucs, CPU) ...")
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        log("  ! demucs failed; falling back to the full mix for alignment")
        log("    " + (proc.stderr or "")[-600:].replace("\n", "\n    "))
        return song
    produced = sep / "htdemucs" / song.stem / "vocals.wav"
    if not produced.exists():
        log(f"  ! unexpected demucs output layout ({produced}); using full mix")
        return song
    shutil.copyfile(produced, out)
    log(f"  vocals ready in {time.time() - t0:.1f}s")
    return out


def transcribe(audio: Path, args, work: Path, song: Path) -> dict:
    song_sig = f"{song.stat().st_size}:{int(song.stat().st_mtime)}"
    cache = work / "asr.json"
    if cache.exists() and not args.force:
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            if data.get("words") and data.get("song_sig") == song_sig and data.get("model") == args.model:
                log(f"  reusing transcription ({len(data['words'])} words)")
                return data
        except Exception:
            pass
    log("  running faster-whisper ...")
    t0 = time.time()
    data = asr.transcribe(
        audio,
        model_size=args.model,
        model_dir=(args.model_dir or Path.home() / ".cache" / "s2v" / "whisper").resolve(),
        language=None if args.lang == "auto" else args.lang,
        initial_prompt=args.hint or None,
    )
    data["model"] = args.model
    data["song_sig"] = song_sig
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    log(f"  transcript: {len(data['words'])} words, language={data.get('language')} "
        f"({time.time() - t0:.1f}s)")
    return data


def translate_lines(lines, lang, args, work: Path) -> list[str] | None:
    target = args.trans_lang
    if target == "zh-CN" and lang == "zh":
        return None
    if args.translation_file:
        log(f"  using translation file {args.translation_file}")
        return translate.load_translation_file(Path(args.translation_file), len(lines))
    if not args.translate:
        return None
    key = translate.resolve_key(args.gemini_key, provider=args.provider)
    if not key:
        log(f"  ! no API key for {args.provider} (set its env var or fill the key); skipping translation")
        return None
    model = args.gemini_model
    cfg = translate.PROVIDERS.get(args.provider, {})
    if args.provider != "gemini" and model.startswith("gemini") and cfg.get("models"):
        model = cfg["models"][0]
    log(f"  translating {len(lines)} lines to {target} with {args.provider}/{model} ...")
    t0 = time.time()
    try:
        out = translate.translate_lines(
            [ln.text for ln in lines], lang, key, model,
            cache_path=work / "translation_cache.json",
            target_lang=target,
            provider=args.provider,
        )
        log(f"  translation done ({time.time() - t0:.1f}s)")
        return out
    except Exception as exc:
        log(f"  ! translation failed: {exc}; rendering without it")
        return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="s2v.run",
        description="Turn a song + plain lyrics into a subtitled lyric video.",
    )
    p.add_argument("song", type=Path, help="audio file (wav/mp3/flac/m4a...)")
    p.add_argument("-l", "--lyrics", type=Path, help="plain lyrics text file (optional when --lrc/--lrc-auto supplies text)")
    p.add_argument("--lang", default="auto", choices=["auto", "zh", "ja", "en", "fr", "ko"])
    p.add_argument("--bg", type=Path, help="background image / gif / video (optional)")
    p.add_argument("--out", type=Path, help="output .mp4 (default: <song>_lyrics.mp4)")
    p.add_argument("--work-dir", type=Path, help="cache directory (default: <song>_work)")
    p.add_argument("--title", help="optional song title card")
    p.add_argument("--artist", help="optional artist, shown under the title")
    p.add_argument("--hint", default="", help="topic hint for the ASR decoder (names, chorus)")
    p.add_argument("--lrc", type=Path, help="use an existing synced LRC instead of ASR alignment")
    p.add_argument("--lrc-auto", action="store_true",
                   help="look up synced LRC on LRCLIB (needs --title, ideally --artist)")
    p.add_argument("--vocals", type=Path, help="use your own vocal stem, skip demucs")
    p.add_argument("--no-demucs", action="store_true", help="align on the full mix")
    p.add_argument("--no-snap", action="store_true", help="disable RMS snapping to the vocal stem")
    p.add_argument("--translate", dest="translate", action="store_true", default=True)
    p.add_argument("--no-translate", dest="translate", action="store_false")
    p.add_argument("--trans-lang", default="zh-CN",
                   help="target language code for the small translation line (zh-CN, en, ja, ...)")
    p.add_argument("--translation-file", type=Path, help="pre-made one-line-per-lyric Chinese file")
    p.add_argument("--gemini-key", help="Gemini API key (or set GEMINI_API_KEY)")
    p.add_argument("--gemini-model", default="gemini-3.8-flash")
    p.add_argument("--provider", default="gemini",
                   help="LLM provider for translation: gemini/openai/anthropic/deepseek/qwen/...")
    p.add_argument("--model", default="medium", help="faster-whisper model (tiny..large-v3)")
    p.add_argument("--model-dir", type=Path, help="where Whisper models are cached")
    p.add_argument("--no-karaoke", action="store_true", help="plain subtitles, no sweep")
    p.add_argument("--font", help="main subtitle font (default: Meiryo / Microsoft YaHei / Arial)")
    p.add_argument("--trans-font", default="Microsoft YaHei", help="font for the Chinese translation line")
    p.add_argument("--sub-font", help="override the main subtitle font")
    p.add_argument("--sub-size", type=float, default=100.0,
                   help="main subtitle size in percent of the default (70-140)")
    p.add_argument("--sub-color", default="#FFFFFF", help="main subtitle colour (#RRGGBB)")
    p.add_argument("--sub-y", type=float, default=73.2,
                   help="main subtitle vertical centre in percent of the frame height (55-90)")
    p.add_argument("--sub-align", choices=("left", "center", "right"), default="center")
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--crf", type=int, default=18)
    p.add_argument("--preset", default="medium")
    p.add_argument("--force", action="store_true", help="ignore cached stems/transcripts")
    args = p.parse_args(argv)

    t_all = time.time()
    song: Path = args.song.expanduser().resolve()
    if not song.exists():
        raise SystemExit(f"song not found: {song}")
    lyrics_path: Path | None = args.lyrics.expanduser().resolve() if args.lyrics else None
    if lyrics_path is not None and not lyrics_path.exists():
        raise SystemExit(f"lyrics not found: {lyrics_path}")
    if args.bg and not args.bg.exists():
        raise SystemExit(f"background not found: {args.bg}")
    if lyrics_path is None and not args.lrc and not args.lrc_auto:
        raise SystemExit("need lyrics: pass -l lyrics.txt, or --lrc/--lrc-auto")

    work = (args.work_dir or song.with_name(song.stem + "_work")).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out = (args.out or song.with_name(song.stem + "_lyrics.mp4")).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    bg = args.bg.expanduser().resolve() if args.bg else None

    video_ext = {".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"}
    audio = song
    if song.suffix.lower() in video_ext:
        audio = work / "song_audio.wav"
        if args.force or not audio.exists() or audio.stat().st_size < 1000:
            proc = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(song), "-vn",
                 "-ac", "2", "-ar", "44100", str(audio)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if proc.returncode != 0 or not audio.exists():
                raise SystemExit(f"could not extract audio from video: {proc.stderr[-300:]}")
        if bg is None:
            bg = song
        log("  video detected: extracted audio, using the video itself as background")

    duration = ffprobe_duration(audio)
    if not args.lrc and args.lrc_auto:
        text = lyrics_db.fetch_lrclib(args.title or "", args.artist or "", duration)
        if text:
            auto_path = work / "auto.lrc"
            auto_path.write_text(text, encoding="utf-8")
            args.lrc = auto_path
            log(f"  LRCLIB hit: {args.title or ''} / {args.artist or ''}")
        else:
            log("  LRCLIB: no synced lyrics found; falling back to ASR")

    lrc_entries = None
    if args.lrc:
        lrc_entries = align.load_lrc(Path(args.lrc))
        if not lrc_entries:
            raise SystemExit(f"LRC has no timestamped lines: {args.lrc}")

    if lyrics_path is not None:
        lines_text = load_lyrics(lyrics_path)
    elif lrc_entries is not None:
        # The LRC is authoritative and already contains the words; no separate
        # lyrics file is needed when auto-fetch/upload supplies a timeline.
        lines_text = [text for _, text in lrc_entries if text.strip()]
        log("  no lyrics file: using the LRC text")
    else:
        raise SystemExit("LRCLIB did not find synced lyrics; provide -l lyrics.txt")

    lang = args.lang if args.lang != "auto" else textutil.detect_language("".join(lines_text))
    lines_text = [t for t in lines_text if textutil.tokenize_spans(t, lang)]
    if not lines_text:
        raise SystemExit("lyric file has no usable text")
    log(f"[1/6] {len(lines_text)} lyric lines, language={lang}")

    state_path = work / "state.json"
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    state.update({"song": str(song), "lyrics_sha": sha1_text("\n".join(lines_text)),
                  "lang": lang, "model": args.model})
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    duration = ffprobe_duration(audio)
    log(f"[2/6] separating vocals")
    if args.vocals:
        vocals = args.vocals.resolve()
        if not vocals.exists():
            raise SystemExit(f"vocals not found: {vocals}")
    elif args.no_demucs:
        vocals = audio
        log("  skipped (--no-demucs)")
    else:
        vocals = separate_vocals(audio, work, args.force)

    log(f"[3/6] aligning lyrics to audio")
    if args.lrc:
        entries = align.load_lrc(Path(args.lrc))
        lines = align.align_from_lrc_entries(entries, lang, duration)
        log(f"  using LRC times: {len(lines)} lines")
        if not lines:
            log("  ! LRC matched nothing; falling back to even distribution")
            lines = align.distribute_evenly(lines_text, lang, duration)
        else:
            log(f"  aligned {len(lines)} lines from LRC")
    else:
        data = transcribe(vocals, args, work, song)
        words = data.get("words") or []
        if not words:
            log("  ! no words from ASR; distributing lines evenly")
            lines = align.distribute_evenly(lines_text, lang, duration)
        else:
            lrc_fallback = lyric_align_entries(words, lyrics_path, lang, work)
            if lrc_fallback:
                lines = align.align_from_lrc_entries(lrc_fallback, lang, duration)
                log(f"  lyric-align fallback: {len(lines)} lines")
            else:
                try:
                    lines = align.align_from_asr(lines_text, words, lang, audio_duration=duration)
                except RuntimeError as exc:
                    log(f"  ! {exc}; distributing lines evenly")
                    lines = align.distribute_evenly(lines_text, lang, duration)
                log(f"  aligned {sum(len(l.units) for l in lines)} units")
    if not args.no_snap and vocals.suffix.lower() == ".wav":
        align.snap_to_vocals(lines, vocals)
        log("  snapped line starts to vocal energy")
    if duration:
        for line in lines:
            line.end = min(line.end, max(line.start + 0.6, duration - 0.05))

    log("[4/6] translations / furigana")
    if args.force:
        (work / "translation_cache.json").unlink(missing_ok=True)
    trans = translate_lines(lines, lang, args, work)
    if trans:
        for line, t in zip(lines, trans):
            line.translation = t.strip()
        (work / "lyrics_zh.txt").write_text("\n".join(trans), encoding="utf-8")
    if lang == "ja":
        for line in lines:
            line.ruby = textutil.furigana(line.text)
        log(f"  furigana on {sum(len(l.ruby or []) for l in lines)} kanji runs")

    log("[5/6] building subtitles")
    ass_text = assgen.build_ass(
        lines, lang,
        width=args.width, height=args.height,
        main_font=args.font,
        translation_font=args.trans_font,
        title=args.title, artist=args.artist,
        karaoke=not args.no_karaoke,
        sub_font=args.sub_font,
        sub_size=args.sub_size,
        sub_color=args.sub_color,
        sub_y=args.sub_y,
        sub_align=args.sub_align,
    )
    ass_path = work / "subtitles.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    assgen.write_srt(lines, work / "subtitles.srt")
    assgen.write_lrc(lines, work / "subtitles.lrc")
    shutil.copyfile(work / "subtitles.srt", out.with_suffix(".srt"))
    shutil.copyfile(work / "subtitles.lrc", out.with_suffix(".lrc"))

    log("[6/6] rendering video")
    render.render(
        audio, bg, ass_path, out,
        width=args.width, height=args.height, fps=args.fps,
        crf=args.crf, preset=args.preset,
    )
    log(f"done in {time.time() - t_all:.1f}s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
