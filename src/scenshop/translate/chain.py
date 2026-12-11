"""Run several translators in order, moving only the units a provider could not handle.

* A translator that raises ``ProviderError`` (down, bad key, rate limited) hands *all* pending
  units to the next one.
* Units a translator *refuses* (``refused=True``) go to the next, and so do their ``shorten``
  calls only if the primary cannot.
* Dialogue is never dropped or reworded: units nobody translated come back ``refused=True``
  carrying their original text, and the pipeline keeps the original audio for them.
* On a job not rated adult, a cloud refusal restricts the remaining units to providers that allow
  explicit content (the job is effectively promoted to adult routing).
"""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from scenshop.domain.cost import ProviderUsage
from scenshop.domain.dubbing import DubUnit, TranslatedUnit
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.jobs import ContentRating
from scenshop.domain.language import LanguageCode
from scenshop.ports.speech import ProgressFn
from scenshop.ports.translate import CostEstimating, Translator
from scenshop.translate.ledger import CostLedger

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Member:
    translator: Translator
    allows_explicit: bool
    local: bool


class ChainTranslator:
    """A ``Translator`` that delegates to ``members`` in order."""

    def __init__(self, members: Sequence[Member], ledger: CostLedger | None = None) -> None:
        if not members:
            msg = "a translator chain needs at least one translator"
            raise ValueError(msg)
        self._members = list(members)
        self.ledger = ledger or CostLedger()
        self.name = members[0].translator.name
        self.notes: dict[str, Any] = {}
        for m in self._members:
            attach = getattr(m.translator, "attach_ledger", None)
            if callable(attach):
                attach(self.ledger)

    # ---- bookkeeping exposed to the pipeline (metadata only) ------------------------------
    def usage(self) -> list[ProviderUsage]:
        return self.ledger.entries()

    def _note(self, key: str, value: Any) -> None:
        self.notes[key] = value

    def estimate_usd(self, input_tokens: int, output_tokens: int) -> float | None:
        """Price of the primary translator (fallbacks are only used when it fails)."""
        primary = self._members[0].translator
        if isinstance(primary, CostEstimating):
            return primary.estimate_usd(input_tokens, output_tokens)
        return 0.0 if self._members[0].local else None

    # ---- Translator ------------------------------------------------------------------------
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
        done: dict[int, TranslatedUnit] = {}
        pending = list(units)
        promoted = False
        errors: list[str] = []
        for index, member in enumerate(self._members):
            if not pending:
                break
            if promoted and not member.allows_explicit:
                continue
            try:
                results = member.translator.translate(
                    pending,
                    source=source,
                    target=target,
                    rating=rating,
                    max_chars=max_chars,
                    progress=progress,
                    glossary=glossary,
                )
            except ScenshopError as exc:
                if exc.code is ErrorCode.COST_LIMIT_EXCEEDED:
                    raise
                errors.append(f"{member.translator.name}: {exc.code.value}")
                log.warning(
                    "translator %s failed (%s); trying the next",
                    member.translator.name,
                    exc.code.value,
                )
                continue
            by_id = {r.unit_id: r for r in results}
            still: list[DubUnit] = []
            for unit in pending:
                got = by_id.get(unit.id)
                if got is None or got.refused:
                    still.append(unit)
                else:
                    done[unit.id] = got
            if still and rating is not ContentRating.ADULT and not member.local and not promoted:
                promoted = True
                self._note("promoted_to_adult_routing", True)
                log.warning(
                    "%s refused %d unit(s); restricting the rest to explicit-capable providers",
                    member.translator.name,
                    len(still),
                )
            if still and index + 1 < len(self._members):
                self._note(
                    "refusal_fallbacks", int(self.notes.get("refusal_fallbacks", 0)) + len(still)
                )  # type: ignore[call-overload]
            pending = still
        if pending and not done and errors:
            msg = "no translator could handle the job (" + "; ".join(errors) + ")"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        for unit in pending:  # nobody translated these: keep the original, flagged
            done[unit.id] = TranslatedUnit(
                unit_id=unit.id,
                text=unit.text,
                max_chars=(max_chars or {}).get(unit.id),
                refused=True,
            )
        if pending:
            self._note("unresolved_units", len(pending))
        return [done[u.id] for u in units]

    def shorten(
        self, text: str, *, language: LanguageCode, max_chars: int, rating: ContentRating
    ) -> str | None:
        for member in self._members:
            promoted = rating is not ContentRating.ADULT and self.notes.get(
                "promoted_to_adult_routing"
            )
            if promoted and not member.allows_explicit:
                continue
            try:
                shorter = member.translator.shorten(
                    text, language=language, max_chars=max_chars, rating=rating
                )
            except ScenshopError as exc:
                if exc.code is ErrorCode.COST_LIMIT_EXCEEDED:
                    raise
                continue
            if shorter:
                return shorter
        return None
