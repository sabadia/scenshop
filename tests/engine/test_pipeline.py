import json
from pathlib import Path

import pytest

from scenshop.adapters.fakes import FakeProviders, build_fake_providers
from scenshop.adapters.fakes.providers import FakeStt, FakeToolkit, FakeTranslator
from scenshop.domain.errors import CancelledError, ErrorCode, ScenshopError
from scenshop.domain.jobs import ArtifactKind, OutputSelection
from scenshop.domain.media import MediaInfo
from scenshop.domain.stages import Stage
from scenshop.engine.cancel import CancelToken
from scenshop.engine.pipeline import PipelineEngine
from tests.engine.helpers import FixedGate, ListSink, make_ctx


def stages_seen(sink: ListSink) -> list[str]:
    seen: list[str] = []
    for e in sink.of("stage_progress"):
        if e.stage.value not in seen:
            seen.append(e.stage.value)
    return seen


def test_subtitles_only_runs_text_stages_and_writes_srt_and_vtt(tmp_path: Path) -> None:
    from scenshop.domain.jobs import SubtitleFormat

    sink = ListSink()
    gate = FixedGate()
    ctx = make_ctx(
        tmp_path,
        sink=sink,
        gate=gate,
        auto_confirm=True,
        subtitle_formats=[SubtitleFormat.SRT, SubtitleFormat.VTT],
    )
    artifacts = PipelineEngine().run(ctx)
    assert stages_seen(sink) == [
        "probe", "extract_audio", "detect_language", "transcribe", "segment", "translate",
        "subtitles",
    ]  # fmt: skip
    names = {a.filename for a in artifacts}
    assert names == {"clip.en.srt", "clip.en.vtt", "clip.report.json"}
    srt = (tmp_path / "out" / "clip.en.srt").read_text()
    assert srt.startswith("1\n00:00:00,000 --> 00:00:02,500\n[en] line 0")
    assert (tmp_path / "out" / "clip.en.vtt").read_text().startswith("WEBVTT")
    assert not gate.calls  # auto_confirm skips the gate


def test_events_are_ordered_and_overall_progress_is_monotonic(tmp_path: Path) -> None:
    sink = ListSink()
    PipelineEngine().run(make_ctx(tmp_path, sink=sink, auto_confirm=True))
    overall = [e.overall for e in sink.of("stage_progress")]
    assert overall == sorted(overall)
    assert overall[-1] == pytest.approx(1.0)
    assert all(0 <= o <= 1 for o in overall)
    artifact_events = sink.of("artifact_ready")
    assert {e.artifact.kind for e in artifact_events} == {
        ArtifactKind.SUBTITLES,
        ArtifactKind.REPORT,
    }


def test_confirmation_gate_is_used_and_can_override_language(tmp_path: Path) -> None:
    sink = ListSink()
    gate = FixedGate(answer="ko")
    ctx = make_ctx(tmp_path, sink=sink, gate=gate)
    PipelineEngine().run(ctx)
    assert len(gate.calls) == 1
    assert [e.detection.language for e in sink.of("awaiting_confirmation")] == ["ja"]
    from scenshop.domain.stage_outputs import DetectOutput

    assert ctx.out(Stage.DETECT_LANGUAGE, DetectOutput).source_lang == "ko"


def test_explicit_source_lang_skips_gate(tmp_path: Path) -> None:
    gate = FixedGate()
    PipelineEngine().run(make_ctx(tmp_path, gate=gate, source_lang="ja"))
    assert gate.calls == []


def test_audio_already_in_target_language_is_rejected_for_dubbing(tmp_path: Path) -> None:
    fakes = FakeProviders(stt=FakeStt(language="en"))
    ctx = make_ctx(
        tmp_path, fakes=fakes, auto_confirm=True, outputs=OutputSelection(dub_audio=True)
    )
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code == ErrorCode.INVALID_REQUEST
    assert exc.value.stage == Stage.DETECT_LANGUAGE


def test_full_dub_produces_track_and_report_without_content(tmp_path: Path) -> None:
    sink = ListSink()
    ctx = make_ctx(
        tmp_path,
        sink=sink,
        auto_confirm=True,
        outputs=OutputSelection(dub_audio=True, subtitles=True),
    )
    artifacts = PipelineEngine().run(ctx)
    kinds = {a.kind for a in artifacts}
    assert {ArtifactKind.DUB_AUDIO, ArtifactKind.SUBTITLES, ArtifactKind.REPORT} <= kinds
    # audio-only input: the dub track is the deliverable, no container mux
    assert ArtifactKind.DUBBED_MEDIA not in kinds
    assert "separate" in stages_seen(sink)
    report = (tmp_path / "out" / "clip.report.json").read_text()
    assert "line 0" not in report  # never any transcript content
    assert "[en]" not in report
    assert '"fit_strategies"' in report


def test_refused_units_keep_original_and_are_reported(tmp_path: Path) -> None:
    fakes = FakeProviders(translator=FakeTranslator(refuse_ids=frozenset({1})))
    ctx = make_ctx(
        tmp_path, fakes=fakes, auto_confirm=True,
        outputs=OutputSelection(dub_audio=True, subtitles=True),
    )  # fmt: skip
    PipelineEngine().run(ctx)
    from scenshop.domain.stage_outputs import SynthesizeOutput

    synthesized = ctx.out(Stage.SYNTHESIZE, SynthesizeOutput)
    assert 1 not in [c.unit_id for c in synthesized.clips]
    srt = (tmp_path / "out" / "clip.en.srt").read_text()
    assert "line 1" in srt  # refused unit keeps the original wording in subtitles
    assert (
        '"refused_unit_ids": [\n    1\n  ]' in (tmp_path / "out" / "clip.report.json").read_text()
    )


def test_long_translations_are_fitted_by_stretching(tmp_path: Path) -> None:
    fakes = FakeProviders(translator=FakeTranslator(expansion=3.0))
    fakes.synthesizer.chars_per_second = 5.0  # slow voice → overflow
    ctx = make_ctx(
        tmp_path, fakes=fakes, auto_confirm=True, outputs=OutputSelection(dub_audio=True)
    )
    PipelineEngine().run(ctx)
    from scenshop.domain.stage_outputs import FitOutput

    fit = ctx.out(Stage.FIT, FitOutput)
    assert fit.results
    assert all(r.drift_s <= 0.6 for r in fit.results)


def test_resume_reuses_checkpoints(tmp_path: Path) -> None:
    sink1 = ListSink()
    PipelineEngine().run(make_ctx(tmp_path, sink=sink1, auto_confirm=True))

    class Boom(FakeStt):
        def transcribe(self, *a, **k):
            raise AssertionError("must not re-transcribe")

    sink2 = ListSink()
    ctx = make_ctx(tmp_path, sink=sink2, auto_confirm=True, fakes=FakeProviders(stt=Boom()))
    # same media file path => same fingerprint; the earlier run lives in tmp_path/work
    PipelineEngine().run(ctx)
    resumed = [e for e in sink2.of("stage_progress") if e.message == "resumed from checkpoint"]
    assert {e.stage for e in resumed} >= {Stage.TRANSCRIBE, Stage.TRANSLATE}


def test_changing_provider_invalidates_downstream_checkpoints(tmp_path: Path) -> None:
    PipelineEngine().run(make_ctx(tmp_path, auto_confirm=True))
    sink = ListSink()
    fakes = FakeProviders(translator=FakeTranslator(name="other-translator"))
    PipelineEngine().run(make_ctx(tmp_path, sink=sink, auto_confirm=True, fakes=fakes))
    ran = {e.stage for e in sink.of("stage_progress") if e.message != "resumed from checkpoint"}
    assert Stage.TRANSLATE in ran
    assert Stage.TRANSCRIBE not in ran


def test_cancel_before_start_raises(tmp_path: Path) -> None:
    token = CancelToken()
    token.cancel()
    with pytest.raises(CancelledError):
        PipelineEngine().run(make_ctx(tmp_path, cancel=token, auto_confirm=True))


def test_cooperative_cancel_in_progress(tmp_path: Path) -> None:
    token = CancelToken()
    sink = ListSink()
    original = sink.emit

    def emit(event):
        original(event)
        if event.type == "stage_progress" and event.stage == Stage.TRANSCRIBE:
            token.cancel()

    sink.emit = emit  # type: ignore[method-assign]
    with pytest.raises(CancelledError):
        PipelineEngine().run(make_ctx(tmp_path, sink=sink, cancel=token, auto_confirm=True))


def test_unexpected_errors_are_wrapped_without_leaking_content(tmp_path: Path) -> None:
    class Leaky(FakeStt):
        def transcribe(self, *a, **k):
            raise ValueError("secret dialogue text")

    ctx = make_ctx(tmp_path, auto_confirm=True, fakes=FakeProviders(stt=Leaky()))
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code == ErrorCode.INTERNAL
    assert "secret dialogue" not in exc.value.message
    assert exc.value.stage == Stage.TRANSCRIBE


def test_provider_errors_get_their_stage_attached(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_FAIL", "translate")
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(make_ctx(tmp_path, auto_confirm=True))
    assert exc.value.code == ErrorCode.PROVIDER_FAILED
    assert exc.value.stage == Stage.TRANSLATE


def test_no_audio_stream_is_a_clear_error(tmp_path: Path) -> None:
    class NoAudio(FakeToolkit):
        def probe(self, path: Path) -> MediaInfo:
            return super().probe(path).model_copy(update={"streams": []})

    providers = build_fake_providers(FakeProviders(toolkit=NoAudio()))
    ctx = make_ctx(tmp_path, auto_confirm=True, providers=providers)
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code == ErrorCode.NO_AUDIO_STREAM


def test_source_subtitles_are_written_in_the_detected_language(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, auto_confirm=True, source_subtitles=True)
    artifacts = PipelineEngine().run(ctx)
    names = {a.filename for a in artifacts}
    assert {"clip.en.srt", "clip.ja.srt"} <= names
    assert "line 0" in (tmp_path / "out" / "clip.ja.srt").read_text()  # original wording
    assert "[en] line 0" in (tmp_path / "out" / "clip.en.srt").read_text()
    languages = {a.language for a in artifacts if a.kind is ArtifactKind.SUBTITLES}
    assert languages == {"en", "ja"}


def test_translation_summary_is_in_the_report_without_any_text(tmp_path: Path) -> None:
    from scenshop.adapters.fakes import FakeProviders
    from scenshop.adapters.fakes.providers import FakeTranslator
    from scenshop.translate.chain import ChainTranslator, Member

    chain = ChainTranslator(
        [
            Member(FakeTranslator(name="cloud", refuse_ids=frozenset({1})), False, False),
            Member(FakeTranslator(name="local"), True, True),
        ]
    )
    fakes = FakeProviders()
    providers = fakes.providers()
    providers.translator = chain
    ctx = make_ctx(tmp_path, providers=providers, auto_confirm=True)
    PipelineEngine().run(ctx)
    report = json.loads((tmp_path / "out" / "clip.report.json").read_text())
    summary = report["translation"]
    assert summary["provider"] == "cloud"
    assert summary["refused_units"] == 0
    assert summary["promoted_to_adult_routing"] is True
    assert summary["refusal_fallbacks"] == 1
    assert summary["usage"] == []
    assert "line 0" not in json.dumps(report)


def test_glossary_reaches_the_translator_and_invalidates_the_checkpoint(tmp_path: Path) -> None:
    from scenshop.adapters.fakes.providers import FakeTranslator

    seen: list[object] = []

    class Spy(FakeTranslator):
        def translate(self, units, **kw):  # type: ignore[no-untyped-def]
            seen.append(kw.get("glossary"))
            return super().translate(units, **kw)

    from scenshop.adapters.fakes import FakeProviders

    providers = FakeProviders(translator=Spy()).providers()
    ctx = make_ctx(tmp_path, providers=providers, auto_confirm=True, glossary={"sensei": "teacher"})
    PipelineEngine().run(ctx)
    assert seen == [{"sensei": "teacher"}]
    again = make_ctx(
        tmp_path, providers=providers, auto_confirm=True, glossary={"sensei": "mentor"}
    )
    PipelineEngine().run(again)
    assert seen[-1] == {"sensei": "mentor"}  # a different glossary is a different translation


def test_synthesis_cost_is_reported_without_any_text(tmp_path: Path) -> None:
    from dataclasses import dataclass

    from scenshop.adapters.fakes.providers import FakeSynthesizer
    from scenshop.domain.cost import ProviderUsage

    @dataclass
    class Billed(FakeSynthesizer):
        def usage(self) -> list[ProviderUsage]:
            return [
                ProviderUsage(
                    provider=self.name, model="m", requests=3, characters=250, cost_usd=0.01
                )
            ]

    providers = FakeProviders().providers()
    providers.synthesizer = Billed(name="billed-tts")
    ctx = make_ctx(
        tmp_path, providers=providers, auto_confirm=True, outputs=OutputSelection(dub_audio=True)
    )
    PipelineEngine().run(ctx)
    report = json.loads((tmp_path / "out" / "clip.report.json").read_text())
    summary = report["synthesis"]
    assert summary["provider"] == "billed-tts"
    assert (summary["characters"], summary["cost_usd"]) == (250, 0.01)
    assert summary["cost_is_estimate"] is True
    assert summary["clips"] > 0
    assert "line 0" not in json.dumps(report)


def test_free_synthesizers_leave_no_synthesis_note(tmp_path: Path) -> None:
    ctx = make_ctx(
        tmp_path,
        providers=FakeProviders().providers(),
        auto_confirm=True,
        outputs=OutputSelection(dub_audio=True),
    )
    PipelineEngine().run(ctx)
    assert "synthesis" not in json.loads((tmp_path / "out" / "clip.report.json").read_text())


def test_stt_gets_a_16k_mono_copy_of_the_vocals_stem_not_the_raw_stem(tmp_path: Path) -> None:
    from dataclasses import dataclass, field

    @dataclass
    class RecordingStt(FakeStt):
        heard: list[Path] = field(default_factory=list)

        def transcribe(self, audio, language, progress):
            self.heard.append(audio)
            return super().transcribe(audio, language, progress)

    stt = RecordingStt()
    providers = FakeProviders(stt=stt).providers(separation=True)
    ctx = make_ctx(
        tmp_path, providers=providers, auto_confirm=True,
        outputs=OutputSelection(dub_audio=True),
    )  # fmt: skip
    PipelineEngine().run(ctx)
    assert [p.name for p in stt.heard] == ["vocals.16k.wav"]  # resampled, not stems/vocals.wav
