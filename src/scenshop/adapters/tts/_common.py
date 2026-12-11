"""Helpers shared by the TTS adapters (no heavy imports)."""

import wave
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from scenshop.domain.audio import VoiceInfo
from scenshop.domain.errors import ErrorCode, ProviderError


def clean_text(text: str) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        msg = "nothing to synthesize: the text is empty"
        raise ProviderError(msg, code=ErrorCode.INVALID_REQUEST)
    return cleaned


def write_float_wav(path: Path, samples: NDArray[np.floating], rate: int) -> float:
    """Write mono float samples in [-1, 1] as 16-bit PCM; returns the duration in seconds."""
    pcm = (np.clip(np.asarray(samples, dtype=np.float64), -1.0, 1.0) * 32767.0).astype("<i2")
    return write_pcm16(path, pcm.tobytes(), rate)


def write_pcm16(path: Path, frames: bytes, rate: int) -> float:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return len(frames) / 2 / rate


def alternate_genders(voices: list[VoiceInfo]) -> list[VoiceInfo]:
    """Order voices female, male, female, ... so neighbouring speakers sound different."""
    female = [v for v in voices if v.gender != "male"]
    male = [v for v in voices if v.gender == "male"]
    out: list[VoiceInfo] = []
    for i in range(max(len(female), len(male))):
        out += female[i : i + 1] + male[i : i + 1]
    return out
