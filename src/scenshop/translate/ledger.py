"""A per-job tally of translation usage with an optional hard cost limit."""

import threading

from scenshop.domain.cost import ProviderUsage
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.translate.pricing import estimate_cost_usd, merge


class CostLedger:
    def __init__(self, limit_usd: float | None = None) -> None:
        self.limit_usd = limit_usd
        self._entries: list[ProviderUsage] = []
        self._lock = threading.Lock()

    def record(
        self,
        *,
        provider: str,
        model: str,
        price_provider: str | None,
        input_tokens: int,
        output_tokens: int,
    ) -> None:
        cost = estimate_cost_usd(
            provider_id=price_provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        entry = ProviderUsage(
            provider=provider,
            model=model,
            requests=1,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
        )
        with self._lock:
            self._entries.append(entry)

    @property
    def total_usd(self) -> float:
        with self._lock:
            return sum(e.cost_usd or 0.0 for e in self._entries)

    def entries(self) -> list[ProviderUsage]:
        with self._lock:
            return merge(self._entries)

    def check(self) -> None:
        """Raise when the spend so far has reached the limit (checked between batches)."""
        if self.limit_usd is not None and self.total_usd >= self.limit_usd:
            msg = (
                f"translation cost limit reached (${self.total_usd:.4f} of "
                f"${self.limit_usd:.2f}); raise --max-cost to continue"
            )
            raise ScenshopError(msg, code=ErrorCode.COST_LIMIT_EXCEEDED)
