from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from scenshop.domain.errors import ErrorCode, ErrorInfo, ScenshopError
from scenshop.domain.events import (
    AwaitingConfirmation,
    JobFailed,
    ProgressEvent,
    StageProgress,
    StateChanged,
)
from scenshop.domain.jobs import (
    ContentRating,
    CostEstimate,
    CostLine,
    DubRequest,
    Job,
    JobState,
    OutputSelection,
)
from scenshop.domain.language import LanguageDetection
from scenshop.domain.stages import STAGE_ORDER, Stage
from tests.helpers import assert_json_snapshot


def _req(**kw: object) -> DubRequest:
    base: dict[str, object] = {"input_path": "x.mp4", "outputs": OutputSelection(subtitles=True)}
    base.update(kw)
    return DubRequest.model_validate(base)


def test_request_defaults() -> None:
    r = _req()
    assert r.target_lang == "en"
    assert r.source_lang is None
    assert r.content_rating == ContentRating.GENERAL


def test_request_needs_an_output() -> None:
    with pytest.raises(ValidationError, match="at least one output"):
        _req(outputs=OutputSelection())


def test_request_needs_a_media_reference() -> None:
    with pytest.raises(ValidationError, match="provide media_id or input_path"):
        _req(input_path=None)
    assert _req(media_id="m1").media_id == "m1"  # the API passes both: id plus resolved path


def test_request_rejects_same_language() -> None:
    with pytest.raises(ValidationError, match="identical"):
        _req(source_lang="EN", target_lang="en-GB")


def test_cloning_requires_consent() -> None:
    with pytest.raises(ValidationError, match="consent"):
        _req(clone_voice=True)
    assert _req(clone_voice=True, consent_acknowledged=True).clone_voice


def test_cloning_rejected_for_adult_jobs() -> None:
    with pytest.raises(ValidationError, match=ErrorCode.CLONING_NOT_ALLOWED.value):
        _req(clone_voice=True, consent_acknowledged=True, content_rating="adult")


def test_job_state_terminal() -> None:
    assert JobState.SUCCEEDED.is_terminal
    assert not JobState.INTERRUPTED.is_terminal
    assert not JobState.AWAITING_CONFIRMATION.is_terminal


def test_stage_order_is_pipeline_order() -> None:
    assert STAGE_ORDER[0] is Stage.PROBE
    assert STAGE_ORDER[-1] is Stage.MUX
    assert STAGE_ORDER.index(Stage.TRANSLATE) < STAGE_ORDER.index(Stage.SYNTHESIZE)


def test_cost_total() -> None:
    cost = CostEstimate(
        lines=[
            CostLine(provider="a", unit="min", quantity=2, usd=0.1),
            CostLine(provider="b", unit="1k chars", quantity=3, usd=0.2),
        ]
    )
    assert cost.total_usd == pytest.approx(0.3)


def test_error_to_info() -> None:
    err = ScenshopError("boom", code=ErrorCode.TOOL_MISSING, retryable=True, stage=Stage.MUX)
    assert err.to_info() == ErrorInfo(
        code=ErrorCode.TOOL_MISSING, message="boom", retryable=True, stage=Stage.MUX
    )


def test_event_union_round_trip() -> None:
    adapter = TypeAdapter(ProgressEvent)
    jid = uuid4()
    events = [
        StateChanged(job_id=jid, state=JobState.RUNNING),
        StageProgress(
            job_id=jid,
            stage=Stage.TRANSCRIBE,
            stage_index=4,
            stage_count=9,
            progress=0.5,
            overall=0.3,
        ),
        AwaitingConfirmation(
            job_id=jid, detection=LanguageDetection(language="fr", confidence=0.9)
        ),
        JobFailed(job_id=jid, error=ErrorInfo(code=ErrorCode.INTERNAL, message="x")),
    ]
    for event in events:
        restored = adapter.validate_json(adapter.dump_json(event))
        assert restored == event
        assert type(restored) is type(event)


def test_event_progress_bounds() -> None:
    with pytest.raises(ValidationError):
        StageProgress(
            job_id=uuid4(), stage=Stage.MUX, stage_index=0, stage_count=1, progress=1.2, overall=0
        )


def test_new_job_defaults() -> None:
    job = Job(request=_req())
    assert job.state == JobState.QUEUED
    assert job.progress == 0.0
    assert job.error is None


def test_contract_schema_snapshots() -> None:
    assert_json_snapshot("events.schema.json", TypeAdapter(ProgressEvent).json_schema())
    assert_json_snapshot("dub_request.schema.json", DubRequest.model_json_schema())
    assert_json_snapshot("job.schema.json", Job.model_json_schema())
