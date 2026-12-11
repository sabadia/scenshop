"""Follow a job's events and render them with Rich. Presentation only."""

from collections.abc import Callable
from uuid import UUID

from rich.console import Console
from rich.progress import BarColumn, Progress, TaskID, TextColumn, TimeElapsedColumn

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.events import AwaitingConfirmation, JobFailed, StageProgress, StateChanged
from scenshop.domain.jobs import CostEstimate, Job, JobState
from scenshop.domain.language import LanguageDetection
from scenshop.services.job_manager import JobManager

Ask = Callable[[LanguageDetection, CostEstimate], str | None]
"""Return the confirmed language (``""`` = accept detection) or ``None`` to abort."""


def follow(manager: JobManager, job_id: UUID, console: Console, ask: Ask) -> Job:
    """Render events until the job settles; returns the final job."""
    progress = Progress(
        TextColumn("[bold]{task.fields[stage]:<16}"),
        BarColumn(),
        TextColumn("{task.percentage:>3.0f}%"),
        TimeElapsedColumn(),
        TextColumn("{task.fields[message]}"),
        console=console,
        transient=False,
    )
    task: TaskID = progress.add_task("job", total=1.0, stage="queued", message="")
    progress.start()
    try:
        for event in manager.events(job_id, poll_s=0.2):
            if isinstance(event, StageProgress):
                progress.update(
                    task,
                    completed=event.overall,
                    stage=event.stage.value,
                    message=event.message or "",
                )
            elif isinstance(event, AwaitingConfirmation):
                progress.stop()
                answer = ask(event.detection, event.cost_estimate)
                if answer is None:
                    manager.cancel(job_id)
                else:
                    manager.confirm(job_id, answer or None)
                progress.start()
            elif isinstance(event, StateChanged):
                progress.update(
                    task, message=event.state.value if not event.state.is_terminal else ""
                )
            elif isinstance(event, JobFailed):
                progress.update(task, message="failed")
    except KeyboardInterrupt:
        progress.stop()
        console.print("[yellow]cancelling…[/yellow]")
        manager.cancel(job_id)
        manager.wait(job_id, 10)
    finally:
        progress.stop()
    return manager.wait(job_id, 5)


def raise_for_job(job: Job) -> None:
    """Translate a non-successful final state into the error the CLI maps to an exit code."""
    if job.state is JobState.SUCCEEDED:
        return
    if job.state is JobState.CANCELLED:
        msg = "job cancelled"
        raise ScenshopError(msg, code=ErrorCode.CANCELLED)
    if job.error is not None:
        raise ScenshopError(
            job.error.message,
            code=job.error.code,
            retryable=job.error.retryable,
            stage=job.error.stage,
        )
    msg = f"job ended in state {job.state.value}"
    raise ScenshopError(msg, code=ErrorCode.INTERNAL)
