"""Tiny stdlib WAV helpers so fakes need neither ffmpeg nor numpy."""

import wave
from pathlib import Path

RATE = 16000


def write_silence(path: Path, duration_s: float, *, rate: int = RATE) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(duration_s * rate))
    return path


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())
