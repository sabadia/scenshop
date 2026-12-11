"""JobManager: queue, supervise, cancel and resume jobs (ADR 0003).

One spawned subprocess per job (isolation: a crashing or hung model never takes the
server down, and cancellation can always fall back to killing the process). Events flow
worker -> multiprocessing.Queue -> relay thread -> store (monotonic ``seq``) -> subscribers.
The manager is synchronous and thread-based so the CLI can use it directly and the API
can wrap it in a thread pool.
"""

import logging
import multiprocessing as mp
import queue
import shutil
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import TypeAdapter

from scenshop.config.settings import Settings
from scenshop.domain.editing import EditableTranscript, LineEdit
from scenshop.domain.errors import ErrorCode, ErrorInfo, ScenshopError
from scenshop.domain.events import (
    ArtifactReady,
    AwaitingConfirmation,
    JobFailed,
    ProgressEvent,
    StageProgress,
    StateChanged,
)
from scenshop.domain.jobs import DubRequest, Job, JobState
from scenshop.domain.policy import ensure_cloning_allowed
from scenshop.observability.logging import trace_context
from scenshop.ports.store import JobStore
from scenshop.services.transcript import apply_edits, invalidate_downstream, read_transcript
from scenshop.services.worker import worker_main

log = logging.getLogger(__name__)
_EVENT = TypeAdapter(ProgressEvent)
_RESUMABLE = {JobState.INTERRUPTED, JobState.FAILED, JobState.CANCELLED}
_EDITABLE = _RESUMABLE | {JobState.SUCCEEDED}
_STALE_AFTER = timedelta(seconds=120)
Recover = Literal["all", "stale", "none"]


class _Running:
    def __init__(self, proc: Any, control: Any, events: Any) -> None:
        self.proc = proc
        self.control = control
        self.events = events
        self.cancel_requested = False
        self.hard_killed = False
        self.done = threading.Event()  # set once the supervisor has fully wound down


class JobManager:
    def __init__(
        self,
        settings: Settings,
        store: JobStore,
        *,
        cancel_grace_s: float = 3.0,
    ) -> None:
        self.settings = settings
        self.store = store
        self.cancel_grace_s = cancel_grace_s
        self._ctx = mp.get_context("spawn")
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._running: dict[UUID, _Running] = {}
        self._pending: queue.Queue[UUID | None] = queue.Queue()
        self._slots = threading.Semaphore(settings.jobs.max_concurrent_jobs)
        self._dispatcher: threading.Thread | None = None
        self._supervisors: set[threading.Thread] = set()
        self._stopping = False

    # ---- lifecycle ---------------------------------------------------------

    def start(self, *, recover: Recover = "all") -> list[UUID]:
        """Start dispatching; optionally recover jobs a dead process left active.

        ``all``: the server owns the database, every active job is orphaned.
        ``stale``: a short-lived CLI shares the database with other processes; only jobs idle
        for two minutes are considered dead. ``none``: leave everything alone.
        """
        interrupted: list[UUID] = []
        if recover == "all":
            interrupted = self.store.mark_interrupted()
        elif recover == "stale":
            interrupted = self.store.mark_interrupted(
                updated_before=datetime.now(UTC) - _STALE_AFTER
            )
        for job_id in interrupted:
            self._record(StateChanged(job_id=job_id, state=JobState.INTERRUPTED))
        self._dispatcher = threading.Thread(target=self._dispatch, name="job-dispatch", daemon=True)
        self._dispatcher.start()
        return interrupted

    def shutdown(self, *, grace_s: float = 2.0) -> None:
        """Stop dispatching and stop running workers; their jobs become ``interrupted``."""
        self._stopping = True
        self._pending.put(None)
        with self._lock:
            running = list(self._running.items())
        # Kill rather than cancel: interrupted jobs resume from their checkpoints.
        for _, run in running:
            run.proc.terminate()
        deadline = time.monotonic() + grace_s
        for _, run in running:
            run.proc.join(max(deadline - time.monotonic(), 0.1))
            if run.proc.is_alive():
                run.proc.kill()
                run.proc.join(2)
        if self._dispatcher:
            self._dispatcher.join(2)
        with self._lock:
            supervisors = list(self._supervisors)
        for thread in supervisors:  # let them record the final state before the store closes
            thread.join(10)
        with self._lock:
            self._cond.notify_all()

    # ---- commands ----------------------------------------------------------

    def submit(self, request: DubRequest) -> Job:
        ensure_cloning_allowed(request)
        if request.input_path is None:
            msg = "media_id jobs are resolved by the API layer; pass input_path"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        if not request.input_path.is_file():
            msg = f"input file not found: {request.input_path.name}"
            raise ScenshopError(msg, code=ErrorCode.MEDIA_NOT_FOUND)
        job = Job(request=request)
        self.store.create(job)
        self._record(StateChanged(job_id=job.id, state=JobState.QUEUED))
        self._pending.put(job.id)
        return job

    def get(self, job_id: UUID) -> Job:
        job = self.store.get(job_id)
        if job is None:
            msg = f"job {job_id} not found"
            raise ScenshopError(msg, code=ErrorCode.JOB_NOT_FOUND)
        return job

    def list_jobs(self, *, state: JobState | None = None, limit: int = 50) -> list[Job]:
        return self.store.list_jobs(state=state, limit=limit)

    def confirm(self, job_id: UUID, source_lang: str | None = None) -> None:
        job = self.get(job_id)
        if job.state is not JobState.AWAITING_CONFIRMATION:
            msg = f"job is {job.state.value}, not awaiting confirmation"
            raise ScenshopError(msg, code=ErrorCode.JOB_STATE_CONFLICT)
        run = self._running_of(job_id)
        run.control.put(f"confirm:{source_lang or ''}")

    def cancel(self, job_id: UUID) -> Job:
        job = self.get(job_id)
        if job.state.is_terminal:
            return job
        with self._lock:
            run = self._running.get(job_id)
        if run is None:
            if job.state in {JobState.PROBING, JobState.AWAITING_CONFIRMATION, JobState.RUNNING}:
                msg = "job is running in another process; cancel it there"
                raise ScenshopError(msg, code=ErrorCode.JOB_STATE_CONFLICT)
            self._record(
                StateChanged(job_id=job_id, state=JobState.CANCELLED)
            )  # queued/interrupted
            return self.get(job_id)
        run.cancel_requested = True
        run.control.put("cancel")
        threading.Thread(target=self._hard_cancel, args=(run,), daemon=True).start()
        return job

    def resume(self, job_id: UUID) -> Job:
        job = self.get(job_id)
        if job.state not in _RESUMABLE:
            msg = f"job is {job.state.value}; only interrupted, failed or cancelled jobs resume"
            raise ScenshopError(msg, code=ErrorCode.JOB_STATE_CONFLICT)
        self._settle(job_id)
        job = self.get(job_id)
        job.error = None
        self.store.update(job)
        self._record(StateChanged(job_id=job_id, state=JobState.QUEUED))
        self._pending.put(job_id)
        return self.get(job_id)

    # ---- editing -----------------------------------------------------------

    def _editable_work_dir(self, job_id: UUID) -> Path:
        job = self.get(job_id)
        if job.state not in _EDITABLE:
            msg = f"job is {job.state.value}; wait for it to finish before editing"
            raise ScenshopError(msg, code=ErrorCode.JOB_STATE_CONFLICT)
        return self.settings.jobs_dir / str(job_id) / "work"

    def transcript(self, job_id: UUID) -> EditableTranscript:
        work = self._editable_work_dir(job_id)
        return read_transcript(work, self.get(job_id).request.target_lang)

    def edit_transcript(self, job_id: UUID, edits: list[LineEdit]) -> EditableTranscript:
        """Store new translated texts. They take effect on the next :meth:`rerender`."""
        work = self._editable_work_dir(job_id)
        apply_edits(work, edits)
        return read_transcript(work, self.get(job_id).request.target_lang)

    def rerender(self, job_id: UUID, *, voice: str | None = None) -> Job:
        """Render again from the translation: only subtitles, synthesis, fit, mix and mux run."""
        work = self._editable_work_dir(job_id)
        read_transcript(work, self.get(job_id).request.target_lang)  # needs a translation
        invalidate_downstream(work)
        self._settle(job_id)
        job = self.get(job_id)
        if voice is not None:
            job.request = job.request.model_copy(update={"voice": voice})
        job.error = None
        self.store.update(job)
        self._record(StateChanged(job_id=job_id, state=JobState.QUEUED))
        self._pending.put(job_id)
        return self.get(job_id)

    def delete(self, job_id: UUID) -> bool:
        job = self.get(job_id)
        if not job.state.is_terminal and job.state is not JobState.INTERRUPTED:
            msg = "cancel the job before deleting it"
            raise ScenshopError(msg, code=ErrorCode.JOB_STATE_CONFLICT)
        self._settle(job_id)
        shutil.rmtree(self.settings.jobs_dir / str(job_id), ignore_errors=True)
        return self.store.delete(job_id)

    def _settle(self, job_id: UUID) -> None:
        """Wait for a run that already reported its terminal state to finish exiting."""
        with self._lock:
            previous = self._running.get(job_id)
        if previous is not None:
            previous.done.wait(15)

    # ---- observation -------------------------------------------------------

    def events(
        self, job_id: UUID, after_seq: int = 0, *, follow: bool = True, poll_s: float = 0.5
    ) -> Iterator[ProgressEvent]:
        """Replay stored events after ``after_seq``, then follow live until the job settles."""
        self.get(job_id)
        last = after_seq
        while True:
            batch = self._events_since(job_id, last)
            for event in batch:
                last = event.seq
                yield event
            if batch:
                continue
            job = self.get(job_id)
            settled = job.state.is_terminal or job.state is JobState.INTERRUPTED
            if not follow or (settled and not self._events_since(job_id, last)):
                return
            with self._cond:
                self._cond.wait(poll_s)

    def _events_since(self, job_id: UUID, seq: int) -> list[ProgressEvent]:
        """Read under the manager lock so an event is never visible before its job update."""
        with self._lock:
            return self.store.events_since(job_id, seq)

    def wait(self, job_id: UUID, timeout: float | None = None) -> Job:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            job = self.get(job_id)
            if job.state.is_terminal or job.state is JobState.INTERRUPTED:
                return job
            if deadline is not None and time.monotonic() >= deadline:
                return job
            with self._cond:
                self._cond.wait(0.25)

    # ---- internals ---------------------------------------------------------

    def _running_of(self, job_id: UUID) -> _Running:
        with self._lock:
            run = self._running.get(job_id)
        if run is None:
            msg = "job is not running"
            raise ScenshopError(msg, code=ErrorCode.JOB_STATE_CONFLICT)
        return run

    def _dispatch(self) -> None:
        while not self._stopping:
            job_id = self._pending.get()
            if job_id is None:
                return
            job = self.store.get(job_id)
            if job is None or job.state is not JobState.QUEUED:
                continue  # cancelled or deleted while waiting
            while not self._slots.acquire(timeout=0.5):
                if self._stopping:
                    return
            job = self.store.get(job_id)  # it may have been cancelled while waiting for a slot
            if job is None or job.state is not JobState.QUEUED:
                self._slots.release()
                continue
            thread = threading.Thread(
                target=self._supervise, args=(job,), name=f"job-{job_id}", daemon=True
            )
            with self._lock:
                self._supervisors.add(thread)
            thread.start()

    def _supervise(self, job: Job) -> None:
        try:
            self._run_worker(job)
        except Exception:
            log.exception("supervisor for job %s crashed", job.id)
            self._finalize(job.id, None)
        finally:
            with self._lock:
                run = self._running.pop(job.id, None)
                self._supervisors.discard(threading.current_thread())
            if run is not None:
                run.done.set()
            self._slots.release()
            with self._cond:
                self._cond.notify_all()

    def _run_worker(self, job: Job) -> None:
        events = self._ctx.Queue()
        control = self._ctx.Queue()
        proc = self._ctx.Process(
            target=worker_main,
            args=(job.model_dump_json(), events, control, trace_context()),
            name=f"scenshop-job-{job.id}",
            daemon=True,
        )
        run = _Running(proc, control, events)
        with self._lock:
            self._running[job.id] = run
        self._record(StateChanged(job_id=job.id, state=JobState.PROBING))
        try:
            proc.start()
            while True:
                try:
                    raw = events.get(timeout=0.25)
                except queue.Empty:
                    if not proc.is_alive():
                        break
                    continue
                self._record(_EVENT.validate_json(raw))
            # drain anything flushed just before exit
            while True:
                try:
                    self._record(_EVENT.validate_json(events.get_nowait()))
                except queue.Empty:
                    break
            proc.join(5)
            self._finalize(job.id, run)
        finally:
            for q in (events, control):
                q.close()
                q.cancel_join_thread()  # never block on a feeder whose reader has exited
            if not proc.is_alive():
                proc.close()

    def _hard_cancel(self, run: _Running) -> None:
        run.proc.join(self.cancel_grace_s)
        if run.proc.is_alive():
            run.hard_killed = True
            run.proc.terminate()
            run.proc.join(1.0)
            if run.proc.is_alive():
                run.proc.kill()

    def _finalize(self, job_id: UUID, run: _Running | None) -> None:
        """Make sure the job ends in a coherent state even if the worker died abruptly."""
        job = self.store.get(job_id)
        if job is None or job.state.is_terminal:
            return
        if run is not None and run.cancel_requested:
            self._record(StateChanged(job_id=job_id, state=JobState.CANCELLED))
        elif self._stopping:
            self._record(StateChanged(job_id=job_id, state=JobState.INTERRUPTED))
        else:
            code = run.proc.exitcode if run is not None else None
            info = ErrorInfo(
                code=ErrorCode.INTERNAL,
                message=f"worker exited unexpectedly (exit code {code})",
                retryable=True,
            )
            self._record(JobFailed(job_id=job_id, error=info))
            self._record(StateChanged(job_id=job_id, state=JobState.FAILED))

    def _record(self, event: ProgressEvent) -> ProgressEvent:
        """Persist an event, fold it into the job row and wake subscribers."""
        with self._lock:
            stored = self.store.append_event(event)
            job = self.store.get(stored.job_id)
            if job is not None:
                self._fold(job, stored)
                self.store.update(job)
            self._cond.notify_all()
        return stored

    @staticmethod
    def _fold(job: Job, event: ProgressEvent) -> None:
        if isinstance(event, StateChanged):
            job.state = event.state
        elif isinstance(event, StageProgress):
            job.stage = event.stage
            job.progress = event.overall
        elif isinstance(event, AwaitingConfirmation):
            job.state = JobState.AWAITING_CONFIRMATION
            job.detection = event.detection
        elif isinstance(event, ArtifactReady):
            job.artifacts = [a for a in job.artifacts if a.id != event.artifact.id]
            job.artifacts.append(event.artifact)
        elif isinstance(event, JobFailed):
            job.error = event.error
