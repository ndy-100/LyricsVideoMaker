"""Thin wrapper around faster-whisper for word-level timing evidence."""
from __future__ import annotations

import os
import subprocess
import tempfile
from math import gcd
from pathlib import Path

import numpy as np

_MODEL_CACHE: dict[tuple[str, str, str], object] = {}


def _load_audio(path: Path, target_sr: int = 16000) -> np.ndarray:
    """Decode to mono float32 at 16 kHz without relying on PyAV/ffmpeg bindings."""
    import soundfile as sf

    try:
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    except Exception:
        # Formats libsndfile cannot open (m4a/aac): transcode through ffmpeg.
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "decoded.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(path),
                 "-ac", "1", "-ar", str(target_sr), str(wav)],
                check=True, capture_output=True,
            )
            data, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    mono = data.mean(axis=1).astype(np.float32)
    if sr != target_sr:
        from scipy.signal import resample_poly

        g = gcd(int(sr), target_sr)
        mono = resample_poly(mono, target_sr // g, int(sr) // g).astype(np.float32)
    return mono



def load_model(model_size: str, model_dir: Path, compute_type: str = "int8"):
    from faster_whisper import WhisperModel

    key = (model_size, str(model_dir), compute_type)
    if key not in _MODEL_CACHE:
        model_dir.mkdir(parents=True, exist_ok=True)
        _MODEL_CACHE[key] = WhisperModel(
            model_size,
            device="cpu",
            compute_type=compute_type,
            download_root=str(model_dir),
            cpu_threads=max(4, min(16, (os.cpu_count() or 8))),
        )
    return _MODEL_CACHE[key]


def transcribe(
    audio_path: Path,
    model_size: str,
    model_dir: Path,
    language: str | None = None,
    initial_prompt: str | None = None,
    compute_type: str = "int8",
) -> dict:
    model = load_model(model_size, model_dir, compute_type)
    audio = _load_audio(audio_path)
    segments_iter, info = model.transcribe(
        audio,
        language=language,
        task="transcribe",
        beam_size=1,
        best_of=1,
        temperature=0.0,
        word_timestamps=True,
        vad_filter=False,
        condition_on_previous_text=False,
        initial_prompt=initial_prompt,
        no_speech_threshold=0.5,
    )

    words: list[dict] = []
    segments: list[dict] = []
    for seg in segments_iter:
        seg_words = []
        for w in (seg.words or []):
            text = (w.word or "").strip()
            if not text:
                continue
            item = {"text": text, "start": float(w.start), "end": float(w.end)}
            words.append(item)
            seg_words.append(item)
        segments.append({
            "text": seg.text.strip(),
            "start": float(seg.start),
            "end": float(seg.end),
        })

    # If word timestamps are missing, fall back to segment timings.
    if not words:
        for seg in segments:
            words.append({"text": seg["text"], "start": seg["start"], "end": seg["end"]})

    return {
        "language": info.language,
        "language_probability": float(info.language_probability),
        "duration": float(info.duration),
        "words": words,
        "segments": segments,
    }
