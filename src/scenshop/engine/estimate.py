"""Preflight cost estimate: what a job is expected to cost before any paid call is made.

Everything here is a rough *estimate* from public list prices and typical speech rates; the real
spend is tracked by the providers while the job runs. Only quantities are used (seconds,
characters, tokens), never any text.
"""

from dataclasses import dataclass

from scenshop.domain.jobs import CostEstimate, CostLine
from scenshop.engine.rates import chars_per_second
from scenshop.ports.speech import SpeechToText
from scenshop.ports.translate import CostEstimating, Translator

SPEECH_FRACTION = 0.7  # share of a typical programme that is speech
CHARS_PER_TOKEN = 3.5
PROMPT_OVERHEAD_TOKENS = 450  # instructions sent with every batch
UNITS_PER_BATCH = 25
SECONDS_PER_UNIT = 4.0
OUTPUT_EXPANSION = 1.4  # JSON structure and a translation a little longer than the source
REPEAT_FACTOR = 1.15  # retries and shortening requests


@dataclass(frozen=True)
class Prices:
    """List prices for the providers a job will use (``None`` = free or local)."""

    stt_usd_per_hour: float | None = None
    tts_usd_per_1k_chars: float | None = None


def translation_tokens(speech_s: float, source: str, target: str) -> tuple[int, int]:
    """(input, output) tokens to translate ``speech_s`` seconds of speech."""
    source_chars = speech_s * chars_per_second(source)
    batches = max(1, round(speech_s / SECONDS_PER_UNIT / UNITS_PER_BATCH + 0.5))
    tokens_in = int(
        (source_chars / CHARS_PER_TOKEN + batches * PROMPT_OVERHEAD_TOKENS) * REPEAT_FACTOR
    )
    target_chars = speech_s * chars_per_second(target)
    tokens_out = int(target_chars / CHARS_PER_TOKEN * OUTPUT_EXPANSION * REPEAT_FACTOR)
    return tokens_in, tokens_out


def estimate_cost(
    *,
    duration_s: float,
    source: str,
    target: str,
    stt: SpeechToText | None,
    translator: Translator | None,
    tts_name: str | None,
    dub_audio: bool,
    prices: Prices,
    stt_name: str | None = None,
) -> tuple[CostEstimate, list[str]]:
    """Estimate lines for the paid providers, plus providers that could not be priced."""
    lines: list[CostLine] = []
    unpriced: list[str] = []
    speech_s = duration_s * SPEECH_FRACTION

    if stt is not None and prices.stt_usd_per_hour:
        hours = duration_s / 3600
        lines.append(
            CostLine(
                provider=stt_name or stt.name,
                unit="audio hour",
                quantity=round(hours, 4),
                usd=round(hours * prices.stt_usd_per_hour, 6),
            )
        )

    if translator is not None and isinstance(translator, CostEstimating):
        tokens_in, tokens_out = translation_tokens(speech_s, source, target)
        usd = translator.estimate_usd(tokens_in, tokens_out)
        if usd is None:
            unpriced.append(translator.name)
        elif usd > 0:
            lines.append(
                CostLine(
                    provider=translator.name,
                    unit="1k tokens",
                    quantity=round((tokens_in + tokens_out) / 1000, 3),
                    usd=round(usd, 6),
                )
            )

    if dub_audio and tts_name and prices.tts_usd_per_1k_chars:
        chars = speech_s * chars_per_second(target) * REPEAT_FACTOR
        lines.append(
            CostLine(
                provider=tts_name,
                unit="1k characters",
                quantity=round(chars / 1000, 3),
                usd=round(chars / 1000 * prices.tts_usd_per_1k_chars, 6),
            )
        )
    return CostEstimate(lines=lines), unpriced
