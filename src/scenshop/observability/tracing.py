"""Spans, metrics and exception tracking that never carry content (ADR 0005).

A job is one trace: a ``job`` span with a child span per stage, each carrying ids, counts,
durations and cost only. Failures are recorded on the span as an exception so Logfire can group
them into issues, but the exception that is recorded is a *sanitized* copy: its type, error code
and stage plus the original stack frames. The original message and its ``__cause__`` chain are
never sent, because provider and validation errors can embed the dialogue (possibly adult
content) that this project promises never to leave the machine.
"""

import logging
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import logfire

from scenshop.domain.errors import CancelledError, ScenshopError

log = logging.getLogger(__name__)

_STAGE_SECONDS = logfire.metric_histogram(
    "scenshop.stage.duration", unit="s", description="Wall-clock seconds spent in a pipeline stage"
)
_STAGE_FAILURES = logfire.metric_counter(
    "scenshop.stage.failures", description="Pipeline stages that ended in an error"
)
_JOBS_FINISHED = logfire.metric_counter(
    "scenshop.jobs.finished", description="Jobs that reached a terminal state"
)
_JOB_SECONDS = logfire.metric_histogram(
    "scenshop.job.duration", unit="s", description="Wall-clock seconds a job took"
)
_JOB_COST = logfire.metric_histogram(
    "scenshop.job.cost", unit="USD", description="Estimated provider cost of a job"
)
_REALTIME_FACTOR = logfire.metric_histogram(
    "scenshop.job.realtime_factor", description="Processing seconds per second of media"
)


class SanitizedError(Exception):
    """What error tracking sees instead of the real exception: type, code and stage only."""


def sanitize(exc: BaseException) -> SanitizedError:
    """A content-free stand-in for ``exc`` that keeps its stack frames for grouping."""
    if isinstance(exc, ScenshopError):
        stage = exc.stage.value if exc.stage is not None else "-"
        text = f"{type(exc).__name__} code={exc.code.value} stage={stage}"
    else:
        text = f"{type(exc).__name__} (message withheld)"
    clean = SanitizedError(text)
    clean.__traceback__ = exc.__traceback__
    clean.__cause__ = None
    clean.__suppress_context__ = True
    return clean


@contextmanager
def span(name: str, **attributes: Any) -> Generator[logfire.LogfireSpan]:
    """A span that records failures through :func:`sanitize` instead of the raw exception."""
    failure: BaseException | None = None
    with logfire.span(name, **attributes) as current:
        try:
            yield current
        except CancelledError as exc:
            current.set_attribute("outcome", "cancelled")
            failure = exc
        except BaseException as exc:
            current.record_exception(sanitize(exc), escaped=True)
            current.set_level("error")
            failure = exc
    if failure is not None:
        raise failure


@contextmanager
def stage_span(stage: str, index: int, count: int, job_id: str) -> Generator[None]:
    """One pipeline stage: a child span plus duration and failure metrics."""
    started = time.monotonic()
    failed = False
    try:
        with span(
            "stage {stage}", stage=stage, stage_index=index, stage_count=count, job_id=job_id
        ):
            yield
    except CancelledError:
        raise
    except BaseException:
        failed = True
        raise
    finally:
        _STAGE_SECONDS.record(time.monotonic() - started, {"stage": stage})
        if failed:
            _STAGE_FAILURES.add(1, {"stage": stage})


def record_job(
    *, outcome: str, seconds: float, cost_usd: float = 0.0, media_seconds: float = 0.0
) -> None:
    """Metrics for a finished job (``outcome``: succeeded, failed or cancelled)."""
    _JOBS_FINISHED.add(1, {"outcome": outcome})
    _JOB_SECONDS.record(seconds, {"outcome": outcome})
    if cost_usd:
        _JOB_COST.record(cost_usd)
    if outcome == "succeeded" and media_seconds > 0:
        _REALTIME_FACTOR.record(seconds / media_seconds)


def flush(timeout_ms: int = 10_000) -> None:
    """Send everything buffered. Spawned workers exit without running ``atexit`` hooks."""
    try:
        logfire.force_flush(timeout_ms)
    except Exception:
        log.debug("telemetry flush failed", exc_info=False)
