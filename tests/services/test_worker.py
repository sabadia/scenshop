"""Worker logic in-process (no subprocess): terminal states and error mapping."""

from pathlib import Path
from typing import Any

import pytest

from scenshop.adapters.fakes import FakeProviders, build_fake_providers
from scenshop.adapters.fakes.providers import FakeStt
from scenshop.adapters.fakes.wav import write_silence
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode
from scenshop.domain.jobs import DubRequest, Job, JobState, OutputSelection
from scenshop.engine.cancel import CancelToken
from scenshop.services.worker import ControlGate, execute_job, job_dirs
from tests.engine.helpers import ListSink


def make_job(tmp_path: Path, **kw: Any) -> Job:
    media = tmp_path / "clip.wav"
    if not media.exists():
        write_silence(media, 8.0)
    return Job(
        request=DubRequest(
            input_path=media,
            outputs=OutputSelection(subtitles=True),
            auto_confirm=True,
            **kw,
        )
    )


def run(
    job: Job, settings: Settings, fakes: FakeProviders | None = None
) -> tuple[ListSink, CancelToken]:
    sink, cancel = ListSink(), CancelToken()
    execute_job(
        job, settings, sink, ControlGate(cancel), cancel, lambda _s, _j: build_fake_providers(fakes)
    )
    return sink, cancel


def states(sink: ListSink) -> list[JobState]:
    return [e.state for e in sink.of("state_changed")]


def test_success(tmp_path: Path, settings: Settings) -> None:
    job = make_job(tmp_path)
    sink, _ = run(job, settings)
    assert states(sink)[-1] is JobState.SUCCEEDED
    assert JobState.RUNNING in states(sink)
    _, out = job_dirs(settings, job.id)
    assert (out / "clip.en.srt").is_file()


def test_missing_input_fails_with_media_not_found(tmp_path: Path, settings: Settings) -> None:
    job = make_job(tmp_path)
    assert job.request.input_path is not None
    job.request.input_path.unlink()
    sink, _ = run(job, settings)
    failed = sink.of("failed")
    assert failed[0].error.code == ErrorCode.MEDIA_NOT_FOUND
    assert states(sink)[-1] is JobState.FAILED


def test_unexpected_error_is_reported_without_details(tmp_path: Path, settings: Settings) -> None:
    class Boom(FakeStt):
        def detect_language(self, audio: Path):
            raise RuntimeError("private words")

    sink, _ = run(make_job(tmp_path), settings, FakeProviders(stt=Boom()))
    error = sink.of("failed")[0].error
    assert error.code == ErrorCode.INTERNAL
    assert "private words" not in error.message


def test_cancelled_before_start_reports_cancelled(tmp_path: Path, settings: Settings) -> None:
    job = make_job(tmp_path)
    sink, cancel = ListSink(), CancelToken()
    cancel.cancel()
    execute_job(
        job, settings, sink, ControlGate(cancel), cancel, lambda _s, _j: build_fake_providers()
    )
    assert states(sink)[-1] is JobState.CANCELLED


def test_control_gate_blocks_until_answer_and_defaults_to_detected() -> None:
    from scenshop.domain.jobs import CostEstimate
    from scenshop.domain.language import LanguageDetection

    cancel = CancelToken()
    gate = ControlGate(cancel)
    detection = LanguageDetection(language="ja", confidence=0.9)
    gate.deliver("")
    assert gate.confirm(detection, CostEstimate()) == "ja"
    gate.deliver("KO")
    assert gate.confirm(detection, CostEstimate()) == "ko"


def test_control_gate_raises_on_cancel() -> None:
    from scenshop.domain.errors import CancelledError
    from scenshop.domain.jobs import CostEstimate
    from scenshop.domain.language import LanguageDetection

    cancel = CancelToken()
    cancel.cancel()
    with pytest.raises(CancelledError):
        ControlGate(cancel).confirm(
            LanguageDetection(language="ja", confidence=0.9), CostEstimate()
        )
