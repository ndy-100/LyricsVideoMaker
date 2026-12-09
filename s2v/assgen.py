"""ASS subtitle generation (karaoke sweep, ruby/furigana, bilingual translation)."""
from __future__ import annotations

from pathlib import Path

from .align import Line
from . import textutil

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,{main_font},76,&H00FFFFFF,&H00808080,&H00000000,&H78000000,-1,0,0,0,100,100,0,0,1,3.4,1.2,5,40,40,0,1
Style: Trans,{trans_font},40,&H00F0E8D8,&H00F0E8D8,&H00000000,&H78000000,0,0,0,0,100,100,0,0,1,2,0.8,5,40,40,0,1
Style: Ruby,{ruby_font},30,&H00D8D8D8,&H00D8D8D8,&H00000000,&H78000000,0,0,0,0,100,100,0,0,1,1,0,5,40,40,0,1
Style: Title,{main_font},80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H78000000,-1,0,0,0,100,100,0,0,1,3,1.5,5,40,40,0,1
"""

MAIN_Y = 790
TRANS_Y = 902
FONT_FOR_LANG = {
    "ja": "Meiryo",
    "zh": "Microsoft YaHei",
    "en": "Arial",
    "fr": "Arial",
    "ko": "Malgun Gothic",
}


def _ass_color(value: str) -> str:
    h = (value or "#FFFFFF").strip().lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b.upper()}{g.upper()}{r.upper()}"


def _tc(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return (
        text.replace("\\", "＼")
        .replace("{", "｛")
        .replace("}", "｝")
        .replace("\n", " ")
    )


def _fit_size(text: str, base: int, max_width: int = 1680) -> int:
    if not text:
        return base
    w = textutil.est_width(text, base)
    if w <= max_width:
        return base
    return max(int(base * 0.55), int(base * max_width / w))


def _karaoke_text(line: Line, font_size: int) -> str:
    text = line.text
    units = [u for u in line.units if u.start is not None]
    if not units:
        return _esc(text)

    # keep durations inside the event window
    span = max(0.2, line.end - line.start)
    raw_total = sum(max(0.02, (u.end or u.start) - u.start) for u in units)
    scale = min(1.0, span / raw_total) if raw_total > 0 else 1.0

    pieces: list[str] = []
    cursor = 0
    for u in units:
        if u.pos > cursor:
            pieces.append("{\\k0}" + _esc(text[cursor:u.pos]))
        dur = max(1, int(round(((u.end or u.start) - u.start) * scale * 100)))
        pieces.append(f"{{\\kf{dur}}}" + _esc(text[u.pos:u.end_pos]))
        cursor = max(cursor, u.end_pos)
    if cursor < len(text):
        pieces.append("{\\k0}" + _esc(text[cursor:]))
    return "".join(pieces)


def _ruby_events(
    line: Line, font_size: int, ruby_size: int, duration: str, center_x: int, main_y: int
) -> list[str]:
    events: list[str] = []
    if not line.ruby:
        return events
    width = textutil.est_width(line.text, font_size)
    x_start = center_x - width / 2.0
    y = main_y - font_size * 0.62 - 4
    for seg in line.ruby:
        start, end = seg["start"], seg["end"]
        prefix_w = textutil.est_width(line.text[:start], font_size)
        surf_w = textutil.est_width(line.text[start:end], font_size)
        x = x_start + prefix_w + surf_w / 2.0
        reading = _esc(seg["reading"])
        ev = (
            f"Dialogue: 0,{_tc(line.start)},{duration},Ruby,,0,0,0,,"
            f"{{\\an5\\pos({x:.1f},{y:.1f})\\fs{ruby_size}\\bord1\\shad0\\fad(100,160)}}{reading}"
        )
        events.append(ev)
    return events


def build_ass(
    lines: list[Line],
    lang: str,
    width: int = 1920,
    height: int = 1080,
    main_font: str | None = None,
    translation_font: str = "Microsoft YaHei",
    title: str | None = None,
    artist: str | None = None,
    karaoke: bool = True,
    sub_font: str | None = None,
    sub_size: float = 100.0,
    sub_color: str = "#FFFFFF",
    sub_y: float = 73.2,
    sub_align: str = "center",
) -> str:
    main_font = sub_font or main_font or FONT_FOR_LANG.get(lang, "Arial")
    size_scale = max(0.5, min(2.0, float(sub_size) / 100.0))
    head = ASS_HEADER.format(
        w=width, h=height,
        main_font=main_font,
        trans_font=translation_font,
        ruby_font="Meiryo",
    )
    events: list[str] = []
    main_y = int(height * max(0.40, min(0.95, float(sub_y) / 100.0)))
    main_base = max(30, int(height * 0.0704 * size_scale))
    latin_base = max(28, int(height * 0.0648 * size_scale))
    trans_y = min(int(height * 0.95), main_y + int(main_base * 1.35))
    main_color = _ass_color(sub_color)
    margin = int(width * 0.06)
    trans_base = max(22, int(height * 0.0370))
    ruby_max = max(16, int(height * 0.028))
    max_width = int(width * 0.875)

    if title:
        t_end = 4.8
        if lines:
            t_end = min(t_end, max(1.2, lines[0].start))
        title_size = int(height * 0.074)
        artist_size = max(20, int(height * 0.037))
        text = _esc(title)
        if artist:
            text += f"\\N{{\\fs{artist_size}\\b0}}" + _esc(artist)
        events.append(
            f"Dialogue: 0,0:00:00.30,{_tc(t_end)},Title,,0,0,0,,"
            f"{{\\an5\\pos({width // 2},{height // 2 - int(height * 0.037)})\\fs{title_size}\\fad(500,600)}}{text}"
        )

    for idx, line in enumerate(lines):
        if line.end <= line.start:
            continue
        base = main_base if lang in ("ja", "zh", "ko") else latin_base
        fs = _fit_size(line.text, base, max_width)
        line_w = min(max_width, textutil.est_width(line.text, fs))
        if sub_align == "left":
            center_x = margin + line_w / 2
            main_anchor, trans_x, main_x = 4, margin, margin
        elif sub_align == "right":
            center_x = width - margin - line_w / 2
            main_anchor, trans_x, main_x = 6, width - margin, width - margin
        else:
            center_x = width / 2
            main_anchor, trans_x, main_x = 5, center_x, center_x
        if lang == "ja":
            ruby_size = max(14, min(ruby_max, int(fs * 0.38)))
        else:
            ruby_size = 0
        start = line.start
        next_start = lines[idx + 1].start if idx + 1 < len(lines) else None
        planned_end = line.end + 0.35
        if next_start is not None:
            planned_end = min(planned_end, max(line.end, next_start - 0.02))
        end = planned_end
        body = _karaoke_text(line, fs) if karaoke else _esc(line.text)
        events.append(
            f"Dialogue: 0,{_tc(start)},{_tc(end)},Main,,0,0,0,,"
            f"{{\\an{main_anchor}\\pos({main_x:.1f},{main_y})\\fs{fs}\\b1\\c{main_color}\\fad(100,170)}}{body}"
        )
        if lang == "ja" and ruby_size:
            events.extend(_ruby_events(line, fs, ruby_size, _tc(end), center_x, main_y))
        if line.translation:
            tfs = _fit_size(line.translation, trans_base, max_width)
            events.append(
                f"Dialogue: 0,{_tc(start)},{_tc(end)},Trans,,0,0,0,,"
                f"{{\\an{main_anchor}\\pos({trans_x:.1f},{trans_y})\\fs{tfs}\\fad(100,170)}}{_esc(line.translation)}"
            )

    return head + "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(events) + "\n"


def write_srt(lines: list[Line], path: Path) -> None:
    def tc(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = int(t % 60)
        ms = int(round((t - int(t)) * 1000))
        if ms == 1000:
            s += 1
            ms = 0
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    out: list[str] = []
    for i, line in enumerate(lines, 1):
        text = line.text
        if line.translation and line.translation != line.text:
            text += "\n" + line.translation
        out.append(f"{i}\n{tc(line.start)} --> {tc(line.end)}\n{text}\n")
    path.write_text("\n".join(out), encoding="utf-8")


def write_lrc(lines: list[Line], path: Path) -> None:
    out: list[str] = []
    for line in lines:
        t = line.start
        m = int(t // 60)
        s = t % 60
        out.append(f"[{m:02d}:{s:05.2f}]{line.text}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
