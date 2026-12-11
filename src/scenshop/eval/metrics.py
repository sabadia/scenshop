"""Pure metric helpers: word error rate, percentiles and tonal-content share."""

import math
import re
import unicodedata
from collections.abc import Sequence

import numpy as np


def normalize_words(text: str) -> list[str]:
    """Lower-case words with punctuation and accents removed, so WER ignores formatting."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9']+", plain)


def wer(reference: str, hypothesis: str) -> float:
    """Word error rate: (substitutions + deletions + insertions) / reference words."""
    ref, hyp = normalize_words(reference), normalize_words(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        current = [i]
        for j, h in enumerate(hyp, start=1):
            cost = 0 if r == h else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1] / len(ref)


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile (``q`` in 0..100); 0.0 for no data."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def tonal_share(samples: np.ndarray, rate: int, frequencies: Sequence[float], width: float = 3.0):
    """Share of spectral energy within ``width`` Hz of ``frequencies`` (0..1)."""
    if len(samples) == 0:
        return 0.0
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
    freqs = np.fft.rfftfreq(len(samples), 1 / rate)
    tonal = sum(float(spectrum[np.abs(freqs - f) < width].sum()) for f in frequencies)
    return tonal / max(float(spectrum.sum()), 1e-12)
