"""Port for translation."""

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from scenshop.domain.cost import ProviderUsage
from scenshop.domain.dubbing import DubUnit, TranslatedUnit
from scenshop.domain.jobs import ContentRating
from scenshop.domain.language import LanguageCode
from scenshop.ports.speech import ProgressFn


@runtime_checkable
class UsageReporting(Protocol):
    """Optional: translators that track tokens/cost expose it for the job report."""

    def usage(self) -> list[ProviderUsage]: ...


@runtime_checkable
class CostEstimating(Protocol):
    """Optional: translators that can price a job before running it."""

    def estimate_usd(self, input_tokens: int, output_tokens: int) -> float | None:
        """Estimated cost, ``0.0`` for local models, ``None`` when the price is unknown."""
        ...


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
        glossary: Mapping[str, str] | None = None,
    ) -> list[TranslatedUnit]:
        """Translate every unit, honouring per-unit ``max_chars`` budgets when given.

        ``glossary`` maps source terms to their required target rendering.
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
