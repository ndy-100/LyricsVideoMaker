"""FFmpeg rendering: loop background + burn ASS subtitles + mux audio."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


def _background_input(bg: Path | None, width: int, height: int, fps: int) -> list[str]:
    if bg is None:
        return ["-f", "lavfi", "-i", f"color=c=0x0E1220:s={width}x{height}:r={fps}"]
    ext = bg.suffix.lower()
    if ext == ".gif":
        return ["-ignore_loop", "0", "-i", str(bg)]
    if ext in IMAGE_EXT:
        return ["-loop", "1", "-framerate", str(fps), "-i", str(bg)]
    if ext in VIDEO_EXT:
        return ["-stream_loop", "-1", "-i", str(bg)]
    # Unknown: let ffmpeg probe it as a still image.
    return ["-loop", "1", "-framerate", str(fps), "-i", str(bg)]


def render(
    audio: Path,
    bg: Path | None,
    ass_path: Path,
    out_path: Path,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    crf: int = 18,
    preset: str = "medium",
) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found in PATH")
    if shutil.which("ffprobe") is None:
        pass

    work = ass_path.parent
    # Smooth lower-third darkening: stacked translucent bands approximate a
    # gradient without the hard seam a single drawbox produces.
    bands = 28
    top = int(height * 0.54)
    band_h = max(1, (height - top) // bands)
    boxes = []
    for i in range(bands):
        y = top + i * band_h
        y2 = height if i == bands - 1 else top + (i + 1) * band_h
        alpha = 0.34 * ((i + 1) / bands) ** 1.35
        boxes.append(
            f"drawbox=x=0:y={y}:w={width}:h={y2 - y}:color=black@{alpha:.3f}:t=fill"
        )
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},setsar=1,"
        f"eq=brightness=-0.06:saturation=0.94,"
        + ",".join(boxes)
        + f",subtitles={ass_path.name}"
    )

    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-stats",
        *_background_input(bg, width, height, fps),
        "-i", str(audio),
        "-filter_complex", f"[0:v]{vf}[v]",
        "-map", "[v]", "-map", "1:a",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(fps),
        "-c:a", "aac", "-b:a", "192k",
        "-shortest", "-movflags", "+faststart",
        str(out_path),
    ]
    print(f"  ffmpeg -> {out_path.name}", flush=True)
    proc = subprocess.run(cmd, cwd=str(work), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-2500:]
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}):\n{tail}")
