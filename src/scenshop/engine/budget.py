"""Cost budget for a job: the preflight estimate and the running-spend check.

Metadata only (seconds, characters, tokens, dollars); no text ever passes through here.
"""

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import CostEstimate
from scenshop.domain.providers import BY_NAME
from scenshop.domain.stage_outputs import ProbeOutput
from scenshop.domain.stages import Stage
from scenshop.engine.context import StageContext
from scenshop.engine.estimate import Prices, estimate_cost
from scenshop.ports.providers import Providers
from scenshop.ports.translate import UsageReporting


def preflight(ctx: StageContext, source: str) -> CostEstimate:
    """Estimate what the job will cost with the providers it resolved to."""
    providers = ctx.providers
    media = ctx.out(Stage.PROBE, ProbeOutput).media
    stt = BY_NAME.get(providers.stt.name) if providers.stt else None
    tts = BY_NAME.get(providers.synthesizer.name) if providers.synthesizer else None
    estimate, unpriced = estimate_cost(
        duration_s=media.duration_s or 0.0,
        source=source,
        target=ctx.request.target_lang,
        stt=providers.stt,
        translator=providers.translator,
        tts_name=tts.name if tts else None,
        dub_audio=ctx.request.outputs.dub_audio,
        prices=Prices(
            stt_usd_per_hour=stt.usd_per_audio_hour if stt else None,
            tts_usd_per_1k_chars=tts.usd_per_1k_chars if tts else None,
        ),
    )
    ctx.notes["estimated_cost_usd"] = estimate.total_usd
    if unpriced:
        ctx.notes["unpriced_providers"] = unpriced
    return estimate


def enforce_estimate(ctx: StageContext, estimate: CostEstimate) -> None:
    """Refuse a job whose estimate is already over ``max_cost_usd``, before any paid call."""
    limit = ctx.request.max_cost_usd
    if limit is not None and estimate.total_usd > limit:
        msg = (
            f"estimated cost ${estimate.total_usd:.4f} is over the limit of ${limit:.4f}; "
            "raise --max-cost, choose cheaper providers, or use --profile local"
        )
        raise ScenshopError(msg, code=ErrorCode.COST_LIMIT_EXCEEDED)


def spent_usd(providers: Providers) -> float:
    """Dollars the job's providers report having spent so far (unpriced usage counts as zero)."""
    total = 0.0
    for provider in (providers.translator, providers.synthesizer):
        if isinstance(provider, UsageReporting):
            total += sum(u.cost_usd or 0.0 for u in provider.usage())
    return total


def enforce_spent(ctx: StageContext) -> None:
    """Stop the job when real spend passes ``max_cost_usd``."""
    limit = ctx.request.max_cost_usd
    if limit is None:
        return
    spent = spent_usd(ctx.providers)
    if spent > limit:
        msg = f"cost limit reached: spent ${spent:.4f} of ${limit:.4f}"
        raise ScenshopError(msg, code=ErrorCode.COST_LIMIT_EXCEEDED)
