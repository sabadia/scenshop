"""Spans and error tracking must carry structure, never dialogue (ADR 0005/0006)."""

import json
import logging
from typing import Any

import pytest
from logfire.testing import CaptureLogfire

from scenshop.domain.errors import CancelledError, ErrorCode, ScenshopError
from scenshop.domain.stages import Stage
from scenshop.observability import logging as obs
from scenshop.observability import tracing

SECRET = "THE-DIALOGUE-NEVER-LEAVES"


def _spans(capfire: CaptureLogfire) -> list[dict[str, Any]]:
    return capfire.exporter.exported_spans_as_dict(parse_json_attributes=True)


def _everything(capfire: CaptureLogfire) -> str:
    """All exported telemetry as one string, to search for leaked content."""
    return json.dumps([_spans(capfire), capfire.log_exporter.exported_logs_as_dicts()], default=str)


def _exception_event(span: dict[str, Any]) -> dict[str, Any]:
    return next(e for e in span["events"] if e["name"] == "exception")["attributes"]


def test_a_failing_stage_is_recorded_as_an_exception_without_its_message_or_cause(
    capfire: CaptureLogfire,
) -> None:
    def fail() -> None:
        try:
            raise ValueError(f"cause {SECRET}")
        except ValueError as cause:
            msg = f"validation failed for {SECRET}"
            raise RuntimeError(msg) from cause

    with (
        pytest.raises(RuntimeError, match="validation failed"),
        tracing.stage_span("translate", 5, 9, "job-1"),
    ):
        fail()

    span = next(s for s in _spans(capfire) if s["name"] == "stage {stage}")
    event = _exception_event(span)
    assert event["exception.type"].endswith("SanitizedError")
    assert "RuntimeError" in event["exception.message"]
    assert SECRET not in _everything(capfire)
    assert span["attributes"]["stage"] == "translate"
    assert span["attributes"]["job_id"] == "job-1"


def test_a_stage_error_keeps_its_code_and_stage_but_not_its_text(capfire: CaptureLogfire) -> None:
    error = ScenshopError(
        f"input file not found: {SECRET}.mp4", code=ErrorCode.MEDIA_NOT_FOUND, stage=Stage.PROBE
    )
    with pytest.raises(ScenshopError), tracing.span("job {job_id}", job_id="j"):
        raise error

    span = next(s for s in _spans(capfire) if s["name"] == "job {job_id}")
    message = _exception_event(span)["exception.message"]
    assert ErrorCode.MEDIA_NOT_FOUND.value in message
    assert "probe" in message
    assert SECRET not in _everything(capfire)


def test_the_original_exception_still_reaches_the_caller() -> None:
    boom = RuntimeError("boom")
    with pytest.raises(RuntimeError) as caught, tracing.span("x"):
        raise boom
    assert caught.value is boom


def test_a_cancelled_job_is_an_outcome_not_an_error(capfire: CaptureLogfire) -> None:
    with pytest.raises(CancelledError), tracing.span("job {job_id}", job_id="j"):
        raise CancelledError("cancelled")

    span = next(s for s in _spans(capfire) if s["name"] == "job {job_id}")
    assert span["attributes"]["outcome"] == "cancelled"
    assert not span.get("events")
    assert span["attributes"].get("logfire.level_num", 9) < 17  # below ERROR


def test_log_records_sent_to_logfire_lose_their_exception_details(capfire: CaptureLogfire) -> None:
    import logfire

    logger = logging.getLogger("scenshop.test.leak")
    handler = logfire.LogfireLoggingHandler(console_log=False)
    handler.addFilter(obs._NoExceptionDetails())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        try:
            msg = f"provider echoed {SECRET}"
            raise ValueError(msg)
        except ValueError:
            logger.exception("stage translate failed")
    finally:
        logger.removeHandler(handler)

    text = _everything(capfire)
    assert "stage translate failed" in text
    assert "ValueError" in text
    assert SECRET not in text


def test_request_spans_keep_which_field_was_invalid_but_not_what_was_sent() -> None:
    attributes = {
        "values": {"body": {"text": SECRET}},
        "errors": [
            {"loc": ("body", "edits", 0, "text"), "type": "string_too_long", "input": SECRET}
        ],
    }
    mapped = obs._safe_request_attributes(object(), attributes)
    assert SECRET not in json.dumps(mapped)
    assert mapped["errors"] == [{"loc": ["body", "edits", "0", "text"], "type": "string_too_long"}]
    assert obs._safe_request_attributes(object(), {"values": {"x": SECRET}, "errors": []}) == {}


def test_job_metrics_can_be_recorded_for_every_outcome() -> None:
    for outcome in ("succeeded", "failed", "cancelled"):
        tracing.record_job(outcome=outcome, seconds=3.0, cost_usd=0.01, media_seconds=6.0)
    tracing.flush(timeout_ms=100)


def test_setup_puts_the_exception_filter_on_the_logfire_handler(settings: Any) -> None:
    import logfire

    obs.setup("worker", settings, console=False)
    try:
        remote = [
            h for h in logging.getLogger().handlers if isinstance(h, logfire.LogfireLoggingHandler)
        ]
        assert remote
        assert all(any(isinstance(f, obs._NoExceptionDetails) for f in h.filters) for h in remote)
    finally:
        obs.reset()
