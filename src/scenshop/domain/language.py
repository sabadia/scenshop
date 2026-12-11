"""Language codes and detection results."""

import re
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

_LANG_RE = re.compile(r"^[a-z]{2,3}$")


def normalize_language(value: str) -> str:
    """Normalize ``en-US`` / ``EN_us`` / `` en `` to the primary subtag ``en``."""
    primary = value.strip().lower().replace("_", "-").split("-")[0]
    if not _LANG_RE.match(primary):
        msg = f"not a valid ISO 639 language code: {value!r}"
        raise ValueError(msg)
    return primary


def _normalize(value: object) -> object:
    return normalize_language(value) if isinstance(value, str) else value


LanguageCode = Annotated[str, BeforeValidator(_normalize)]
"""A normalized, lowercase ISO 639-1/-3 primary language subtag."""


class LanguageScore(BaseModel):
    language: LanguageCode
    probability: Annotated[float, Field(ge=0.0, le=1.0)]


class LanguageDetection(BaseModel):
    """Result of spoken-language identification on the primary audio stream."""

    language: LanguageCode
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    alternatives: list[LanguageScore] = []
    speech_seconds: Annotated[float, Field(ge=0.0)] = 0.0
    provider: str | None = None
