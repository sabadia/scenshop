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


_ISO639_2 = {
    "ar": "ara", "bg": "bul", "bn": "ben", "ca": "cat", "cs": "ces", "da": "dan", "de": "deu",
    "el": "ell", "en": "eng", "es": "spa", "et": "est", "fa": "fas", "fi": "fin", "fr": "fra",
    "he": "heb", "hi": "hin", "hr": "hrv", "hu": "hun", "id": "ind", "it": "ita", "ja": "jpn",
    "ko": "kor", "lt": "lit", "lv": "lav", "ms": "msa", "nl": "nld", "no": "nor", "pl": "pol",
    "pt": "por", "ro": "ron", "ru": "rus", "sk": "slk", "sl": "slv", "sr": "srp", "sv": "swe",
    "sw": "swa", "ta": "tam", "te": "tel", "th": "tha", "tr": "tur", "uk": "ukr", "ur": "urd",
    "vi": "vie", "zh": "zho",
}  # fmt: skip


def to_iso639_2(code: str) -> str:
    """Three-letter tag for container metadata (ffmpeg ``language=``); ``und`` if unknown."""
    primary = normalize_language(code)
    if len(primary) == 3:
        return primary
    return _ISO639_2.get(primary, "und")


_WHISPER_NAMES = {
    "en": "english", "zh": "chinese", "de": "german", "es": "spanish", "ru": "russian",
    "ko": "korean", "fr": "french", "ja": "japanese", "pt": "portuguese", "tr": "turkish",
    "pl": "polish", "ca": "catalan", "nl": "dutch", "ar": "arabic", "sv": "swedish",
    "it": "italian", "id": "indonesian", "hi": "hindi", "fi": "finnish", "vi": "vietnamese",
    "he": "hebrew", "uk": "ukrainian", "el": "greek", "ms": "malay", "cs": "czech",
    "ro": "romanian", "da": "danish", "hu": "hungarian", "ta": "tamil", "no": "norwegian",
    "th": "thai", "ur": "urdu", "hr": "croatian", "bg": "bulgarian", "lt": "lithuanian",
    "la": "latin", "mi": "maori", "ml": "malayalam", "cy": "welsh", "sk": "slovak",
    "te": "telugu", "fa": "persian", "lv": "latvian", "bn": "bengali", "sr": "serbian",
    "az": "azerbaijani", "sl": "slovenian", "kn": "kannada", "et": "estonian",
    "mk": "macedonian", "br": "breton", "eu": "basque", "is": "icelandic", "hy": "armenian",
    "ne": "nepali", "mn": "mongolian", "bs": "bosnian", "kk": "kazakh", "sq": "albanian",
    "sw": "swahili", "gl": "galician", "mr": "marathi", "pa": "punjabi", "si": "sinhala",
    "km": "khmer", "sn": "shona", "yo": "yoruba", "so": "somali", "af": "afrikaans",
    "oc": "occitan", "ka": "georgian", "be": "belarusian", "tg": "tajik", "sd": "sindhi",
    "gu": "gujarati", "am": "amharic", "yi": "yiddish", "lo": "lao", "uz": "uzbek",
    "fo": "faroese", "ht": "haitian creole", "ps": "pashto", "tk": "turkmen", "nn": "nynorsk",
    "mt": "maltese", "sa": "sanskrit", "lb": "luxembourgish", "my": "myanmar", "bo": "tibetan",
    "tl": "tagalog", "mg": "malagasy", "as": "assamese", "tt": "tatar", "haw": "hawaiian",
    "ln": "lingala", "ha": "hausa", "ba": "bashkir", "jw": "javanese", "su": "sundanese",
    "yue": "cantonese",
}  # fmt: skip
_NAME_ALIASES = {
    "burmese": "my", "valencian": "ca", "flemish": "nl", "mandarin": "zh", "moldavian": "ro",
    "moldovan": "ro", "castilian": "es", "panjabi": "pa", "pushto": "ps", "sinhalese": "si",
    "letzeburgesch": "lb", "haitian": "ht", "javanese": "jv",
}  # fmt: skip
_BY_NAME = {name: code for code, name in _WHISPER_NAMES.items()} | _NAME_ALIASES


def language_from_name(name: str) -> str | None:
    """``"English"`` -> ``"en"``. Accepts codes too. ``None`` if the name is unknown."""
    key = name.strip().lower()
    if key in _BY_NAME:
        return _BY_NAME[key]
    try:
        return normalize_language(key)
    except ValueError:
        return None


def language_name(code: str) -> str:
    """``"ja"`` -> ``"Japanese"``; unknown codes are returned unchanged."""
    name = _WHISPER_NAMES.get(code)
    return name.title() if name else code


def supported_languages() -> list[tuple[str, str]]:
    """``(code, English name)`` for every language the speech models understand, sorted by name."""
    return sorted(
        ((code, name.title()) for code, name in _WHISPER_NAMES.items()), key=lambda x: x[1]
    )
