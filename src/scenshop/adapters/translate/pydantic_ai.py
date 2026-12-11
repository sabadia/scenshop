"""Pydantic AI backend (Claude, Gemini): tool/structured output with validated retries."""

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
)
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from scenshop.adapters.translate.base import (
    Batch,
    Completion,
    LlmTranslatorBase,
    Malformed,
    Rejected,
    Short,
    ShortCompletion,
)
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.translate.ledger import CostLedger

_AUTH_ERRORS = {401, 403}
_REJECTED = 400  # providers report blocked content as a bad request


def _check_ids(ctx: RunContext[frozenset[int]], out: Batch) -> Batch:
    got = [item.id for item in out.items]
    missing, extra = ctx.deps - set(got), set(got) - ctx.deps
    if missing or extra or len(got) != len(set(got)):
        msg = (
            "Return each id exactly once. "
            f"Missing: {sorted(missing)}; unexpected or repeated: {sorted(extra) or 'duplicates'}."
        )
        raise ModelRetry(msg)
    return out


class PydanticAiTranslator(LlmTranslatorBase):
    def __init__(
        self,
        *,
        name: str,
        model: Model | str,
        model_name: str,
        price_provider: str | None,
        ledger: CostLedger | None = None,
        temperature: float = 0.2,
    ) -> None:
        super().__init__(
            name=name, model_name=model_name, price_provider=price_provider, ledger=ledger
        )
        self._temperature = temperature
        self._batch_agent: Agent[frozenset[int], Batch] = Agent(
            model, output_type=Batch, deps_type=frozenset[int], retries=2, defer_model_check=True
        )
        self._batch_agent.output_validator(_check_ids)
        self._short_agent: Agent[None, Short] = Agent(
            model, output_type=Short, retries=1, defer_model_check=True
        )

    def _complete_batch(
        self, prompt: str, instructions: str, ids: frozenset[int], max_tokens: int
    ) -> Completion:
        try:
            result = self._batch_agent.run_sync(
                prompt,
                deps=ids,
                instructions=instructions,
                model_settings=ModelSettings(temperature=self._temperature, max_tokens=max_tokens),
            )
        except Exception as exc:
            self._raise_for(exc)
            raise  # unreachable: _raise_for always raises
        usage = result.usage
        return result.output.items, int(usage.input_tokens or 0), int(usage.output_tokens or 0)

    def _complete_short(self, text: str, instructions: str) -> ShortCompletion:
        result = self._short_agent.run_sync(
            text,
            instructions=instructions,
            model_settings=ModelSettings(temperature=self._temperature, max_tokens=1024),
        )
        usage = result.usage
        return result.output, int(usage.input_tokens or 0), int(usage.output_tokens or 0)

    def _raise_for(self, exc: Exception) -> None:
        """Translate library exceptions into our control flow, never echoing their text."""
        if isinstance(exc, ScenshopError):
            raise exc
        if isinstance(exc, ContentFilterError):
            raise Rejected from None
        if isinstance(exc, ModelHTTPError):
            status = exc.status_code
            if status in _AUTH_ERRORS:
                msg = f"{self.name} rejected the credentials (HTTP {status})"
                raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE) from None
            if status == _REJECTED:
                raise Rejected from None
            msg = f"{self.name} returned HTTP {status}"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED, retryable=True) from None
        if isinstance(exc, UnexpectedModelBehavior):
            raise Malformed from None
        if isinstance(exc, ModelAPIError):
            msg = f"{self.name} is unreachable ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED, retryable=True) from None
        msg = f"{self.name} failed ({type(exc).__name__})"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from None


__all__ = ["PydanticAiTranslator"]
