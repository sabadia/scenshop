"""Port for translation."""

from collections.abc import Mapping
from typing import Protocol

from scenshop.domain.dubbing import DubUnit, TranslatedUnit
from scenshop.domain.jobs import ContentRating
from scenshop.domain.language import LanguageCode
from scenshop.ports.speech import ProgressFn


class Translator(Protocol):
    name: str

    def translate(
        self,
        units: list[DubUnit],
        *,
        source: LanguageCode,
        target: LanguageCode,
        rating: ContentRating,
        max_chars: Mapping[int, int] | None,
        progress: ProgressFn,
    ) -> list[TranslatedUnit]:
        """Translate every unit, honouring per-unit ``max_chars`` budgets when given.

        Must return one result per input unit, in order. A refusal for a unit is
        reported by setting ``refused=True`` (never by dropping or rewording it).
        """
        ...

    def shorten(
        self, text: str, *, language: LanguageCode, max_chars: int, rating: ContentRating
    ) -> str | None:
        """Rewrite ``text`` (already in ``language``) to at most ``max_chars``, same meaning.

        Returns ``None`` when it cannot (refusal or failure); callers then keep the original.
        """
        ...
