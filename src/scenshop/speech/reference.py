"""Choose and cut a clean reference clip per speaker, for voice cloning.

A good reference is a few seconds to a quarter of a minute of one person speaking alone:
no other speaker overlapping, not clipped, not near silence. Selection is pure (timings in,
timings out); cutting reads the separated vocals stem and writes a mono WAV in the job's work
directory. Reference audio is the user's own material and is never logged or reported.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from scenshop.speech.windows import Window, load_pcm16, write_clip

MIN_S = 6.0  # preferred minimum length
FALLBACK_MIN_S = 3.0  # shorter clips are used only when nothing better exists
MAX_S = 15.0
TARGET_S = 10.0
MAX_GAP_S = 0.6  # silence inside one speaker's run that is still "the same breath"
MIN_RMS_DB = -45.0
MAX_CLIPPED_FRACTION = 0.001


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    speaker: str | None


@dataclass(frozen=True)
class Reference:
    speaker: str
    start: float
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def short(self) -> bool:
        return self.duration < MIN_S


def _runs(spans: Sequence[Span]) -> list[list[Span]]:
    """Consecutive spans of one speaker, with no one else speaking in between."""
    runs: list[list[Span]] = []
    for span in sorted(spans, key=lambda s: (s.start, s.end)):
        if span.speaker is None:
            runs.append([])  # unknown speaker breaks any run
            continue
        last = runs[-1] if runs else None
        if (
            last
            and last[-1].speaker == span.speaker
            and span.start - max(s.end for s in last) <= MAX_GAP_S
        ):
            last.append(span)
        else:
            runs.append([span])
    return [r for r in runs if r]


def _clear_of_others(start: float, end: float, speaker: str, spans: Sequence[Span]) -> bool:
    return not any(s.speaker != speaker and s.start < end and s.end > start for s in spans)


def rank_references(spans: Sequence[Span]) -> dict[str, list[Reference]]:
    """For each speaker, candidate clips best first (closest to ``TARGET_S``, then earliest)."""
    found: dict[str, list[Reference]] = {}
    for run in _runs(spans):
        speaker = run[0].speaker
        assert speaker is not None
        for i in range(len(run)):
            for j in range(i, len(run)):
                start, end = run[i].start, max(s.end for s in run[i : j + 1])
                length = end - start
                if length > MAX_S:
                    break
                if length < FALLBACK_MIN_S or not _clear_of_others(start, end, speaker, spans):
                    continue
                found.setdefault(speaker, []).append(Reference(speaker, start, end))

    def order(ref: Reference) -> tuple[int, float, float]:
        return (0 if ref.duration >= MIN_S else 1, abs(ref.duration - TARGET_S), ref.start)

    return {speaker: sorted(set(refs), key=order) for speaker, refs in found.items()}


def _safe(speaker: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in speaker)[:30]


def acceptable_level(samples: np.ndarray) -> bool:
    """Reject clips that are nearly silent or clipped."""
    if len(samples) == 0:
        return False
    rms = float(np.sqrt(np.mean(samples**2)))
    if rms <= 0 or 20 * np.log10(rms) < MIN_RMS_DB:
        return False
    return float(np.mean(np.abs(samples) >= 0.999)) <= MAX_CLIPPED_FRACTION


def extract_references(
    vocals: Path, spans: Sequence[Span], out_dir: Path
) -> dict[str, tuple[Path, Reference]]:
    """Cut the best acceptable clip per speaker from ``vocals``; speakers with none are omitted."""
    samples, rate = load_pcm16(vocals)
    out: dict[str, tuple[Path, Reference]] = {}
    for speaker, candidates in rank_references(spans).items():
        for ref in candidates:
            chunk = samples[int(ref.start * rate) : int(ref.end * rate)]
            if acceptable_level(chunk):
                name = f"{_safe(speaker)}_{hashlib.sha1(speaker.encode()).hexdigest()[:6]}.wav"  # noqa: S324
                path = write_clip(samples, rate, Window(ref.start, ref.end), out_dir / name)
                out[speaker] = (path, ref)
                break
    return out
