"""Typical speaking rates, used to derive per-unit character budgets for translation."""

# Approximate comfortable dubbing rates in characters per second (language-dependent;
# CJK languages carry more information per character).
_CPS: dict[str, float] = {
    "en": 15.0, "es": 16.5, "fr": 15.5, "de": 14.5, "it": 16.0, "pt": 16.0, "nl": 15.0,
    "ru": 14.0, "pl": 14.5, "tr": 14.5, "ar": 13.0, "hi": 14.0, "id": 15.5, "vi": 15.0,
    "sv": 14.5, "da": 14.5, "no": 14.5, "fi": 13.5, "uk": 14.0, "cs": 14.0, "el": 14.5,
    "he": 13.5, "th": 13.0, "ms": 15.5, "ja": 8.0, "ko": 9.5, "zh": 5.5,
}  # fmt: skip
_DEFAULT_CPS = 14.5


def chars_per_second(language: str) -> float:
    return _CPS.get(language, _DEFAULT_CPS)


def char_budget(duration_s: float, language: str, *, slack: float = 0.95) -> int:
    """Max characters of ``language`` speech that fit in ``duration_s`` seconds."""
    return max(4, int(duration_s * chars_per_second(language) * slack))
