"""Opt-in voice cloning: consent, adult refusal, voice lifecycle and the audit log."""

import json
import math
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from scenshop.adapters.fakes import FakeProviders
from scenshop.adapters.fakes.providers import FakeSeparator, FakeStt, FakeSynthesizer
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.jobs import ContentRating, OutputSelection
from scenshop.domain.stage_outputs import SynthesizeOutput
from scenshop.domain.stages import Stage
from scenshop.engine.cloning import AUDIT_FILE
from scenshop.engine.pipeline import PipelineEngine
from tests.engine.helpers import make_ctx

DUB = OutputSelection(dub_audio=True, subtitles=True)


class ToneSeparator(FakeSeparator):
    """Like the fake, but the vocals stem is audible so reference clips pass the level check."""

    def separate(self, audio: Path, out_dir: Path, progress: Any):  # type: ignore[no-untyped-def]
        result = super().separate(audio, out_dir, progress)
        with wave.open(str(audio)) as src:
            frames, rate = src.getnframes(), src.getframerate()
        with wave.open(str(result.vocals), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(
                b"".join(
                    struct.pack("<h", int(9000 * math.sin(2 * math.pi * 220 * i / rate)))
                    for i in range(frames)
                )
            )
        return result


@dataclass
class CloningSynthesizer(FakeSynthesizer):
    name: str = "fake-cloner"
    created: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    used: list[str] = field(default_factory=list)
    fail_delete: bool = False
    fail_synthesis: bool = False

    def clone_voice(self, reference: Path, *, name: str) -> str:
        assert reference.is_file()
        self.created.append(f"clone{len(self.created) + 1}")
        return self.created[-1]

    def delete_voice(self, voice_id: str) -> None:
        if self.fail_delete:
            msg = "boom"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        self.deleted.append(voice_id)

    def synthesize(self, text: str, **kw: Any):  # type: ignore[no-untyped-def]
        if self.fail_synthesis:
            msg = "tts down"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        self.used.append(kw["voice"])
        return super().synthesize(text, **kw)


def fakes(synth: FakeSynthesizer, *, speakers: int = 1) -> FakeProviders:
    return FakeProviders(
        stt=FakeStt(speakers=speakers), separator=ToneSeparator(), synthesizer=synth
    )  # type: ignore[arg-type]


def run(tmp_path: Path, synth: FakeSynthesizer, *, speakers: int = 1, seconds: float = 14.0, **kw):  # type: ignore[no-untyped-def]
    ctx = make_ctx(
        tmp_path,
        fakes=fakes(synth, speakers=speakers),
        outputs=DUB,
        auto_confirm=True,
        clone_voice=True,
        consent_acknowledged=True,
        seconds=seconds,
        **kw,
    )
    ctx.audit_dir = tmp_path / "audit"
    return ctx


def audit_events(tmp_path: Path) -> list[dict[str, Any]]:
    path = tmp_path / "audit" / AUDIT_FILE
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_cloned_dub_speaks_with_the_cloned_voice_and_deletes_it_afterwards(
    tmp_path: Path,
) -> None:
    synth = CloningSynthesizer()
    ctx = run(tmp_path, synth)
    PipelineEngine().run(ctx)
    assert synth.created == ["clone1"]
    assert set(synth.used) == {"clone1"}
    assert synth.deleted == ["clone1"]
    voices = ctx.out(Stage.SYNTHESIZE, SynthesizeOutput).voices
    assert set(voices.values()) == {"clone1"}
    events = audit_events(tmp_path)
    assert [e["event"] for e in events] == ["consent_recorded", "voice_created", "voice_deleted"]
    assert all(e["job_id"] == str(ctx.job_id) for e in events)
    assert events[0]["consent"] is True
    text = (tmp_path / "audit" / AUDIT_FILE).read_text()
    assert "line " not in text  # no transcript content
    assert ".wav" not in text  # no file names


def test_the_report_counts_cloned_speakers_without_any_content(tmp_path: Path) -> None:
    ctx = run(tmp_path, CloningSynthesizer())
    PipelineEngine().run(ctx)
    report = json.loads((tmp_path / "out" / "clip.report.json").read_text())
    assert "clone1" not in json.dumps(report)
    assert ctx.notes["cloning"]["speakers_cloned"] == 1


def test_voices_are_deleted_even_when_the_job_fails(tmp_path: Path) -> None:
    synth = CloningSynthesizer(fail_synthesis=True)
    with pytest.raises(ScenshopError):
        PipelineEngine().run(run(tmp_path, synth))
    assert synth.created == synth.deleted == ["clone1"]
    assert [e["event"] for e in audit_events(tmp_path)][-1] == "voice_deleted"


def test_a_failed_delete_is_logged_with_the_voice_id_and_never_hides_the_result(
    tmp_path: Path,
) -> None:
    synth = CloningSynthesizer(fail_delete=True)
    PipelineEngine().run(run(tmp_path, synth))  # the dub itself succeeds
    last = audit_events(tmp_path)[-1]
    assert last["event"] == "voice_delete_failed"
    assert last["voice_id"] == "clone1"


def test_a_resumed_job_clones_again_because_the_old_voices_are_gone(tmp_path: Path) -> None:
    synth = CloningSynthesizer()
    PipelineEngine().run(run(tmp_path, synth))
    PipelineEngine().run(run(tmp_path, synth))
    assert synth.created == ["clone1", "clone2"]
    assert synth.deleted == ["clone1", "clone2"]
    assert set(synth.used) == {"clone1", "clone2"}  # never a deleted voice


def test_speakers_without_a_usable_reference_keep_their_stock_voice(tmp_path: Path) -> None:
    synth = CloningSynthesizer()
    ctx = run(tmp_path, synth, speakers=2)  # alternating speakers: every solo run is too short
    PipelineEngine().run(ctx)
    assert synth.created == []
    assert ctx.notes["cloning"]["speakers_cloned"] == 0
    assert all(not v.startswith("clone") for v in synth.used)
    assert [e["event"] for e in audit_events(tmp_path)] == ["consent_recorded"]


def test_the_engine_refuses_without_consent_even_if_the_request_check_was_bypassed(
    tmp_path: Path,
) -> None:
    synth = CloningSynthesizer()
    ctx = run(tmp_path, synth)
    ctx.request = ctx.request.model_copy(update={"consent_acknowledged": False})
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code is ErrorCode.CLONING_NOT_ALLOWED
    assert synth.created == []
    assert not (tmp_path / "audit" / AUDIT_FILE).exists()  # nothing was recorded or created


def test_the_engine_refuses_adult_jobs_even_if_the_request_check_was_bypassed(
    tmp_path: Path,
) -> None:
    synth = CloningSynthesizer()
    ctx = run(tmp_path, synth)
    ctx.request = ctx.request.model_copy(update={"content_rating": ContentRating.ADULT})
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code is ErrorCode.CLONING_NOT_ALLOWED
    assert synth.created == []


def test_a_synthesizer_that_cannot_clone_is_a_clear_error(tmp_path: Path) -> None:
    ctx = run(tmp_path, FakeSynthesizer())
    with pytest.raises(ScenshopError) as exc:
        PipelineEngine().run(ctx)
    assert exc.value.code is ErrorCode.PROVIDER_UNAVAILABLE
    assert "cannot clone" in str(exc.value)
