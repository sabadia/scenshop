"""Find speech-only stretches of a 16-bit PCM WAV and cut clips for language identification."""

import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FRAME_S = 0.03
MIN_WINDOW_S = 0.6
MERGE_GAP_S = 0.35
FLOOR_DB = -45.0
NOISE_MARGIN_DB = 12.0


@dataclass(frozen=True)
class Window:
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def load_pcm16(path: Path) -> tuple[np.ndarray, int]:
    """Mono float32 samples in [-1, 1] and the sample rate (first channel if stereo)."""
    with wave.open(str(path), "rb") as w:
        rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        msg = "only 16-bit PCM WAV is supported"
        raise ValueError(msg)
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data[::channels]
    return data, rate


def speech_windows(samples: np.ndarray, rate: int) -> list[Window]:
    """Energy-based voice activity: frames well above the noise floor, merged and trimmed."""
    frame = max(int(rate * FRAME_S), 1)
    n = len(samples) // frame
    if n == 0:
        return []
    frames = samples[: n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    threshold = max(float(np.percentile(db, 10)) + NOISE_MARGIN_DB, FLOOR_DB)
    active = db > threshold
    windows: list[Window] = []
    start: int | None = None
    for i, on in enumerate(active):
        if on and start is None:
            start = i
        elif not on and start is not None:
            windows.append(Window(start * FRAME_S, i * FRAME_S))
            start = None
    if start is not None:
        windows.append(Window(start * FRAME_S, n * FRAME_S))
    merged: list[Window] = []
    for w in windows:
        if merged and w.start - merged[-1].end <= MERGE_GAP_S:
            merged[-1] = Window(merged[-1].start, w.end)
        else:
            merged.append(w)
    return [w for w in merged if w.duration >= MIN_WINDOW_S]


def pick_detection_windows(
    windows: list[Window], total_s: float, *, count: int = 3, length_s: float = 20.0
) -> list[Window]:
    """Up to ``count`` clips of at most ``length_s`` taken from the longest speech stretches.

    With no detectable speech, falls back to the middle of the file so detection can still run.
    """
    if not windows:
        length = min(length_s, total_s)
        start = max((total_s - length) / 2, 0.0)
        return [Window(start, start + length)] if length > 0 else []
    best = sorted(windows, key=lambda w: w.duration, reverse=True)[:count]
    clips = [Window(w.start, w.start + min(w.duration, length_s)) for w in best]
    return sorted(clips, key=lambda w: w.start)


def write_clip(samples: np.ndarray, rate: int, window: Window, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    chunk = samples[int(window.start * rate) : int(window.end * rate)]
    pcm = (np.clip(chunk, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(dst), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return dst


def split_wav(src: Path, chunk_s: float, dst_dir: Path) -> list[tuple[float, Path]]:
    """Cut a PCM WAV into consecutive chunks of at most ``chunk_s``: ``(offset_s, path)``."""
    dst_dir.mkdir(parents=True, exist_ok=True)
    chunks: list[tuple[float, Path]] = []
    with wave.open(str(src), "rb") as r:
        rate, width, channels = r.getframerate(), r.getsampwidth(), r.getnchannels()
        per_chunk = int(chunk_s * rate)
        index = 0
        while True:
            frames = r.readframes(per_chunk)
            if not frames:
                break
            path = dst_dir / f"chunk_{index:04d}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(channels)
                w.setsampwidth(width)
                w.setframerate(rate)
                w.writeframes(frames)
            chunks.append((index * per_chunk / rate, path))
            index += 1
    return chunks
