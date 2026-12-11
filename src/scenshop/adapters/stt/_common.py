"""Conversion helpers shared by the STT adapters (no heavy imports)."""

import importlib
from collections.abc import Callable, Iterable
from types import ModuleType
from typing import Any

from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.language import LanguageDetection, LanguageScore
from scenshop.domain.transcript import Segment, Word


def import_optional(module: str, install: str) -> ModuleType:
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        msg = f"'{module}' is not installed; install it with: {install}"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE) from exc


def _clamp01(value: float | None) -> float | None:
    return None if value is None else min(max(float(value), 0.0), 1.0)


def make_word(text: str, start: float, end: float, probability: float | None) -> Word | None:
    text = text.strip()
    if not text:
        return None
    start = max(float(start), 0.0)
    return Word(
        text=text, start=start, end=max(float(end), start), confidence=_clamp01(probability)
    )


def make_segment(
    index: int,
    start: float,
    end: float,
    text: str,
    words: Iterable[Word | None] = (),
    *,
    avg_logprob: float | None = None,
    no_speech_prob: float | None = None,
    compression_ratio: float | None = None,
) -> Segment:
    start = max(float(start), 0.0)
    return Segment(
        id=index,
        start=start,
        end=max(float(end), start),
        text=text.strip(),
        words=[w for w in words if w is not None],
        avg_logprob=None if avg_logprob is None else float(avg_logprob),
        no_speech_prob=_clamp01(no_speech_prob),
        compression_ratio=None if compression_ratio is None else float(compression_ratio),
    )


def detection_from_probs(
    probs: Iterable[tuple[str, float]],
    *,
    provider: str,
    speech_seconds: float,
    normalize: Callable[[str], str | None],
) -> LanguageDetection:
    """Top language plus up to three alternatives from ``(language, probability)`` pairs."""
    ranked: list[tuple[str, float]] = []
    for lang, p in probs:
        code = normalize(lang)
        if code is not None:
            ranked.append((code, min(max(float(p), 0.0), 1.0)))
    ranked.sort(key=lambda kv: -kv[1])
    if not ranked:
        msg = "the provider returned no usable language probabilities"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
    (top, conf), rest = ranked[0], ranked[1:4]
    return LanguageDetection(
        language=top,
        confidence=conf,
        alternatives=[LanguageScore(language=lang, probability=p) for lang, p in rest],
        speech_seconds=speech_seconds,
        provider=provider,
    )


def get(obj: Any, name: str, default: Any = None) -> Any:
    """Attribute or key access, so dict-shaped and object-shaped results share one path."""
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)
