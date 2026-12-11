"""Token prices via the ``genai-prices`` data bundled with Pydantic AI (offline lookup)."""

from scenshop.domain.cost import ProviderUsage


def estimate_cost_usd(
    *, provider_id: str | None, model: str, input_tokens: int, output_tokens: int
) -> float | None:
    """Estimated cost, or ``None`` when the model/provider is unknown (local models: 0.0)."""
    if provider_id is None:
        return 0.0
    try:
        from genai_prices import Usage, calc_price

        price = calc_price(
            Usage(input_tokens=input_tokens, output_tokens=output_tokens),
            model_ref=model,
            provider_id=provider_id,
        )
        return float(price.total_price)
    except Exception:
        return None


def merge(items: list[ProviderUsage]) -> list[ProviderUsage]:
    """Combine entries that share provider+model."""
    merged: dict[tuple[str, str], ProviderUsage] = {}
    for item in items:
        key = (item.provider, item.model)
        cur = merged.get(key)
        if cur is None:
            merged[key] = item.model_copy()
            continue
        cur.requests += item.requests
        cur.input_tokens += item.input_tokens
        cur.output_tokens += item.output_tokens
        if cur.cost_usd is None or item.cost_usd is None:
            cur.cost_usd = (
                None
                if (cur.cost_usd is None and item.cost_usd is None)
                else ((cur.cost_usd or 0.0) + (item.cost_usd or 0.0))
            )
        else:
            cur.cost_usd += item.cost_usd
    return list(merged.values())
