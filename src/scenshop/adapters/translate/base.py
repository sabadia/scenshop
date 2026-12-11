"""Shared translator logic: batching, isolating refused lines, refusal checks, cost recording.

Subclasses only implement how one request reaches a model (``_complete_batch`` and
``_complete_short``). Privacy: prompts carry the dialogue (that is the job), but no exception
text, usage record or log line ever does.
"""

import logging
from collections.abc import Mapping

from pydantic import BaseModel

from scenshop.domain.cost import ProviderUsage
from scenshop.domain.dubbing import DubUnit, TranslatedUnit
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.jobs import ContentRating
from scenshop.domain.language import LanguageCode
from scenshop.ports.speech import ProgressFn
from scenshop.translate.ledger import CostLedger
from scenshop.translate.pricing import estimate_cost_usd
from scenshop.translate.prompts import (
    CONTEXT_LINES,
    batch_prompt,
    make_batches,
    shorten_instructions,
    translate_instructions,
)
from scenshop.translate.refusal import looks_like_refusal

log = logging.getLogger(__name__)

MAX_OUTPUT_TOKENS = 8192


class Item(BaseModel):
    id: int
    text: str
    refused: bool = False


class Batch(BaseModel):
    items: list[Item]


class Short(BaseModel):
    text: str
    refused: bool = False


class Rejected(Exception):  # noqa: N818 - internal control flow
    """The provider refused or blocked this content."""


class Malformed(Exception):  # noqa: N818 - internal control flow
    """The model could not produce a usable structured answer."""


Completion = tuple[list[Item], int, int]  # items, input tokens, output tokens
ShortCompletion = tuple[Short, int, int]


def output_budget(batch: list[DubUnit]) -> int:
    return min(MAX_OUTPUT_TOKENS, max(1024, sum(len(u.text) for u in batch) * 3))


class LlmTranslatorBase:
    def __init__(
        self,
        *,
        name: str,
        model_name: str,
        price_provider: str | None,
        ledger: CostLedger | None = None,
    ) -> None:
        self.name = name
        self._model_name = model_name
        self._price_provider = price_provider
        self._ledger = ledger or CostLedger()

    def attach_ledger(self, ledger: CostLedger) -> None:
        self._ledger = ledger

    def usage(self) -> list[ProviderUsage]:
        return self._ledger.entries()

    # ---- backend hooks -------------------------------------------------------------------------
    def _complete_batch(
        self, prompt: str, instructions: str, ids: frozenset[int], max_tokens: int
    ) -> Completion:
        raise NotImplementedError

    def _complete_short(self, text: str, instructions: str) -> ShortCompletion:
        raise NotImplementedError

    # ---- translation ------------------------------------------------------------------------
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
        instructions = translate_instructions(source, target, glossary, has_budgets=bool(max_chars))
        results: dict[int, TranslatedUnit] = {}
        context: list[tuple[str, str]] = []
        batches = make_batches(units)
        for n, batch in enumerate(batches):
            self._ledger.check()
            answers = self._solve(batch, max_chars, context, instructions)
            for unit in batch:
                item = answers[unit.id]
                refused = item.refused or looks_like_refusal(unit.text, item.text)
                results[unit.id] = TranslatedUnit(
                    unit_id=unit.id,
                    text=unit.text if refused else item.text.strip(),
                    max_chars=(max_chars or {}).get(unit.id),
                    refused=refused,
                )
                if not refused:
                    context.append((unit.text, results[unit.id].text))
            context = context[-CONTEXT_LINES:]
            progress((n + 1) / len(batches), None)
        return [results[u.id] for u in units]

    def _solve(
        self,
        batch: list[DubUnit],
        max_chars: Mapping[int, int] | None,
        context: list[tuple[str, str]],
        instructions: str,
    ) -> dict[int, Item]:
        try:
            items, tokens_in, tokens_out = self._complete_batch(
                batch_prompt(batch, max_chars, context),
                instructions,
                frozenset(u.id for u in batch),
                output_budget(batch),
            )
        except (Rejected, Malformed) as problem:
            if len(batch) > 1:  # isolate the offending line(s) instead of failing the batch
                merged: dict[int, Item] = {}
                for unit in batch:
                    merged |= self._solve([unit], max_chars, context, instructions)
                return merged
            if isinstance(problem, Rejected):
                return {batch[0].id: Item(id=batch[0].id, text="", refused=True)}
            msg = f"{self.name} could not produce a usable translation"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED, retryable=True) from None
        self._record(tokens_in, tokens_out)
        return {item.id: item for item in items}

    # ---- shortening (sync loop) ---------------------------------------------------------------
    def shorten(
        self,
        text: str,
        *,
        language: LanguageCode,
        max_chars: int,
        rating: ContentRating,
    ) -> str | None:
        self._ledger.check()
        try:
            out, tokens_in, tokens_out = self._complete_short(
                text, shorten_instructions(language, max_chars)
            )
        except ScenshopError:
            raise
        except Exception as exc:
            log.warning("%s could not shorten a line (%s)", self.name, type(exc).__name__)
            return None
        self._record(tokens_in, tokens_out)
        shorter = out.text.strip()
        unusable = out.refused or not shorter or looks_like_refusal(text, shorter)
        return None if unusable or len(shorter) >= len(text) else shorter

    def estimate_usd(self, input_tokens: int, output_tokens: int) -> float | None:
        return estimate_cost_usd(
            provider_id=self._price_provider,
            model=self._model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    def _record(self, input_tokens: int, output_tokens: int) -> None:
        self._ledger.record(
            provider=self.name,
            model=self._model_name,
            price_provider=self._price_provider,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
