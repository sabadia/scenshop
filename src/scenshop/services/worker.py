"""Job worker: runs one job in its own process and streams events back to the manager.

Protocol (all messages are plain strings so nothing fancy crosses the process boundary):
- events:  worker -> manager, ``ProgressEvent`` JSON on a ``multiprocessing.Queue``
- control: manager -> worker, ``"cancel"`` or ``"confirm:<lang>"``
"""

import logging
import queue
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scenshop.config.settings import Settings, load_settings
from scenshop.domain.errors import CancelledError, ErrorCode, ErrorInfo, ScenshopError
from scenshop.domain.events import JobFailed, ProgressEvent, StateChanged
from scenshop.domain.jobs import CostEstimate, Job, JobState
from scenshop.domain.language import LanguageCode, LanguageDetection, normalize_language
from scenshop.engine.cancel import CancelToken
from scenshop.engine.context import StageContext
from scenshop.engine.pipeline import PipelineEngine
from scenshop.ports.providers import Providers
from scenshop.services.providers_factory import build_providers

log = logging.getLogger(__name__)


class QueueSink:
    def __init__(self, q: Any) -> None:
        self._q = q

    def emit(self, event: ProgressEvent) -> None:
        self._q.put(event.model_dump_json())


class ControlGate:
    """Blocks on the confirmation message; wakes on cancel."""

    def __init__(self, cancel: CancelToken) -> None:
        self._cancel = cancel
        self._answers: queue.Queue[str] = queue.Queue()

    def deliver(self, language: str) -> None:
        self._answers.put(language)

    def confirm(self, detection: LanguageDetection, cost: CostEstimate) -> LanguageCode:
        while True:
            self._cancel.raise_if_cancelled()
            try:
                answer = self._answers.get(timeout=0.2)
            except queue.Empty:
                continue
            return normalize_language(answer) if answer else detection.language


def _control_loop(control_q: Any, cancel: CancelToken, gate: ControlGate) -> None:
    while True:
        try:
            msg = control_q.get()
        except (EOFError, OSError):
            cancel.cancel()  # the manager is gone: stop
            return
        if msg == "cancel":
            cancel.cancel()
        elif isinstance(msg, str) and msg.startswith("confirm:"):
            gate.deliver(msg.split(":", 1)[1])
        elif msg == "stop":
            return


def job_dirs(settings: Settings, job_id: object) -> tuple[Path, Path]:
    base = settings.jobs_dir / str(job_id)
    return base / "work", base / "out"


def execute_job(
    job: Job,
    settings: Settings,
    sink: QueueSink | Any,
    gate: Any,
    cancel: CancelToken,
    providers_factory: Callable[[Settings, Job], Providers] | None = None,
) -> None:
    """Run the pipeline and report the terminal state; never raises for expected failures."""
    try:
        request = job.request
        media = request.input_path
        if media is None:
            msg = "this job has no resolvable input file"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        if not media.is_file():
            msg = f"input file not found: {media.name}"
            raise ScenshopError(msg, code=ErrorCode.MEDIA_NOT_FOUND)
        factory = providers_factory or (lambda s, j: build_providers(s, j.request))
        providers = factory(settings, job)
        work, out = job_dirs(settings, job.id)
        ctx = StageContext(
            job_id=job.id,
            request=request,
            media_path=media,
            workdir=work,
            outdir=out,
            providers=providers,
            sink=sink,
            gate=gate,
            cancel=cancel,
            audit_dir=settings.data_dir / "audit",
        )
        PipelineEngine().run(ctx)
        sink.emit(StateChanged(job_id=job.id, state=JobState.SUCCEEDED))
    except CancelledError:
        sink.emit(StateChanged(job_id=job.id, state=JobState.CANCELLED))
    except ScenshopError as exc:
        _fail(sink, job, exc.to_info())
    except Exception as exc:
        log.exception("job %s crashed", job.id)
        info = ErrorInfo(code=ErrorCode.INTERNAL, message=f"unexpected {type(exc).__name__}")
        _fail(sink, job, info)


def _fail(sink: Any, job: Job, info: ErrorInfo) -> None:
    sink.emit(JobFailed(job_id=job.id, error=info))
    sink.emit(StateChanged(job_id=job.id, state=JobState.FAILED))


def worker_main(
    job_json: str, event_q: Any, control_q: Any, trace: dict[str, str] | None = None
) -> None:
    """Process entry point (spawned). Settings come from the inherited environment/config."""
    from scenshop.observability.logging import attach_trace, setup

    settings = load_settings()
    setup("worker", settings, console=False)
    job = Job.model_validate_json(job_json)
    cancel = CancelToken()
    gate = ControlGate(cancel)
    threading.Thread(target=_control_loop, args=(control_q, cancel, gate), daemon=True).start()
    with attach_trace(trace or {}):
        execute_job(job, settings, QueueSink(event_q), gate, cancel)
