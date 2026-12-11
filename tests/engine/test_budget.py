"""Preflight cost estimate and cost-limit enforcement."""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

import pytest

from scenshop.adapters.fakes import FakeProviders
from scenshop.adapters.fakes.providers import FakeStt, FakeSynthesizer, FakeTranslator
from scenshop.domain.cost import ProviderUsage
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import OutputSelection
from scenshop.domain.language import LanguageDetection
from scenshop.engine.estimate import Prices, estimate_cost, translation_tokens
from scenshop.engine.pipeline import PipelineEngine
from tests.engine.helpers import FixedGate, ListSink, make_ctx


@dataclass
class PricedTranslator(FakeTranslator):
    """Charges $2 per million tokens, in or out."""

    price: float | None = 2.0

    def estimate_usd(self, input_tokens: int, output_tokens: int) -> float | None:
        if self.price is None:
            return None
        return (input_tokens + output_tokens) * self.price / 1_000_000


@dataclass
class CountingSynth(FakeSynthesizer):
    calls: list[int] = field(default_factory=list)
    per_clip_usd: float = 0.0

    def synthesize(self, text, *, voice, language, out_path, unit_id):
        self.calls.append(unit_id)
        return super().synthesize(
            text, voice=voice, language=language, out_path=out_path, unit_id=unit_id
        )

    def usage(self) -> list[ProviderUsage]:
        if not self.per_clip_usd or not self.calls:
            return []
        return [
            ProviderUsage(
                provider=self.name,
                model="m",
                requests=len(self.calls),
                cost_usd=self.per_clip_usd * len(self.calls),
            )
        ]


# ---- the pure estimator -----------------------------------------------------------------------


def test_translation_tokens_grow_with_speech_and_never_go_to_zero() -> None:
    short = translation_tokens(10, "ja", "en")
    long = translation_tokens(600, "ja", "en")
    assert 0 < short[0] < long[0]
    assert 0 < short[1] < long[1]


def test_estimate_prices_each_paid_provider_and_skips_free_ones() -> None:
    fakes = FakeProviders(translator=PricedTranslator())
    estimate, unpriced = estimate_cost(
        duration_s=3600, source="ja", target="en", stt=fakes.stt, translator=None,
        tts_name="elevenlabs-tts", dub_audio=True,
        prices=Prices(stt_usd_per_hour=0.04, tts_usd_per_1k_chars=0.04),
    )  # fmt: skip
    assert {line.unit for line in estimate.lines} == {"audio hour", "1k characters"}
    stt_line = next(line for line in estimate.lines if line.unit == "audio hour")
    assert (stt_line.quantity, stt_line.usd) == (1.0, 0.04)
    assert not unpriced
    free, _ = estimate_cost(
        duration_s=3600, source="ja", target="en", stt=fakes.stt, translator=None,
        tts_name="kokoro", dub_audio=True, prices=Prices(),
    )  # fmt: skip
    assert free.lines == []
    assert free.total_usd == 0


def test_unknown_translator_price_is_reported_not_guessed() -> None:
    estimate, unpriced = estimate_cost(
        duration_s=600, source="ja", target="en", stt=None,
        translator=PricedTranslator(name="mystery", price=None), tts_name=None,
        dub_audio=False, prices=Prices(),
    )  # fmt: skip
    assert estimate.lines == []
    assert unpriced == ["mystery"]


def test_subtitle_only_jobs_have_no_tts_line() -> None:
    estimate, _ = estimate_cost(
        duration_s=600, source="ja", target="en", stt=None, translator=None,
        tts_name="elevenlabs-tts", dub_audio=False, prices=Prices(tts_usd_per_1k_chars=0.04),
    )  # fmt: skip
    assert estimate.lines == []


# ---- in the pipeline --------------------------------------------------------------------------


def synth_of(fakes: FakeProviders) -> CountingSynth:
    assert isinstance(fakes.synthesizer, CountingSynth)
    return fakes.synthesizer


def paid_fakes() -> FakeProviders:
    return FakeProviders(
        stt=FakeStt(name="groq-whisper"),
        translator=PricedTranslator(),
        synthesizer=CountingSynth(name="elevenlabs-tts"),
    )


def test_the_confirmation_gate_and_event_carry_a_real_estimate(tmp_path: Path) -> None:
    sink = ListSink()

    class RecordingGate(FixedGate):
        seen: ClassVar[list[object]] = []

        def confirm(self, detection: LanguageDetection, cost: object) -> str:
            self.seen.append(cost)
            return super().confirm(detection, cost)

    gate = RecordingGate()
    seen = gate.seen
    ctx = make_ctx(
        tmp_path, fakes=paid_fakes(), sink=sink, gate=gate,
        outputs=OutputSelection(dub_audio=True), seconds=60,
    )  # fmt: skip
    PipelineEngine().run(ctx)
    event = sink.of("awaiting_confirmation")[0]
    providers = {line.provider for line in event.cost_estimate.lines}
    assert providers == {"groq-whisper", "fake-translator", "elevenlabs-tts"}
    assert event.cost_estimate.total_usd > 0
    assert seen[0] == event.cost_estimate
    report = json.loads((tmp_path / "out" / "clip.report.json").read_text())
    assert report["estimated_cost_usd"] == pytest.approx(event.cost_estimate.total_usd, rel=0.5)


def test_a_job_whose_estimate_exceeds_the_limit_is_refused_before_any_paid_call(
    tmp_path: Path,
) -> None:
    fakes = paid_fakes()
    ctx = make_ctx(
        tmp_path, fakes=fakes, auto_confirm=True, max_cost_usd=0.000001,
        outputs=OutputSelection(dub_audio=True), seconds=60,
    )  # fmt: skip
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code is ErrorCode.COST_LIMIT_EXCEEDED
    assert "estimated cost" in exc.value.message
    assert synth_of(fakes).calls == []


def test_a_generous_limit_lets_the_job_run(tmp_path: Path) -> None:
    ctx = make_ctx(
        tmp_path, fakes=paid_fakes(), auto_confirm=True, max_cost_usd=50.0,
        outputs=OutputSelection(dub_audio=True), seconds=60,
    )  # fmt: skip
    PipelineEngine().run(ctx)


def test_spend_that_passes_the_limit_mid_job_stops_synthesis(tmp_path: Path) -> None:
    # unpriced synthesizer: the estimate is zero, so only the running-spend check can stop it
    fakes = FakeProviders(synthesizer=CountingSynth(name="surprise-tts", per_clip_usd=1.0))
    ctx = make_ctx(
        tmp_path, fakes=fakes, auto_confirm=True, max_cost_usd=1.5,
        outputs=OutputSelection(dub_audio=True), seconds=60,
    )  # fmt: skip
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code is ErrorCode.COST_LIMIT_EXCEEDED
    assert "cost limit reached" in exc.value.message
    assert len(synth_of(fakes).calls) == 2  # stopped after $2 > $1.5


def test_no_limit_means_no_enforcement(tmp_path: Path) -> None:
    fakes = FakeProviders(synthesizer=CountingSynth(name="surprise-tts", per_clip_usd=100.0))
    ctx = make_ctx(
        tmp_path, fakes=fakes, auto_confirm=True, outputs=OutputSelection(dub_audio=True)
    )
    PipelineEngine().run(ctx)
