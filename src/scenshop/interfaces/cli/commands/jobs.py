"""``scenshop jobs ...``: list, inspect, cancel and resume jobs."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer
from rich.console import Console
from rich.table import Table

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import JobState
from scenshop.interfaces.cli.commands.dub import deliver
from scenshop.interfaces.cli.errors import guarded
from scenshop.interfaces.cli.progress import follow, raise_for_job
from scenshop.interfaces.cli.state import get_state
from scenshop.services.job_manager import JobManager

jobs_app = typer.Typer(help="Inspect and control dubbing jobs.", no_args_is_help=True)

_STATE_STYLE = {
    JobState.SUCCEEDED: "green",
    JobState.FAILED: "red",
    JobState.CANCELLED: "yellow",
    JobState.INTERRUPTED: "yellow",
}


def resolve_job_id(manager: JobManager, text: str) -> UUID:
    """Accept a full id or an unambiguous prefix (like git)."""
    try:
        return UUID(text)
    except ValueError:
        pass
    matches = [j.id for j in manager.list_jobs(limit=500) if str(j.id).startswith(text.lower())]
    if len(matches) == 1:
        return matches[0]
    msg = f"no job matches '{text}'" if not matches else f"'{text}' matches {len(matches)} jobs"
    raise ScenshopError(msg, code=ErrorCode.JOB_NOT_FOUND)


def _manager(ctx: typer.Context) -> JobManager:
    manager = get_state(ctx).container.job_manager
    manager.start(recover="stale")
    return manager


@jobs_app.command("ls")
@guarded
def ls(
    ctx: typer.Context,
    state: Annotated[JobState | None, typer.Option(help="Only jobs in this state.")] = None,
    limit: Annotated[int, typer.Option(min=1, max=500)] = 20,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """List recent jobs, newest first."""
    jobs = _manager(ctx).list_jobs(state=state, limit=limit)
    if as_json:
        typer.echo("[" + ",".join(j.model_dump_json() for j in jobs) + "]")
        return
    table = Table("id", "state", "progress", "input", "target", "created", header_style="bold")
    for j in jobs:
        style = _STATE_STYLE.get(j.state, "cyan")
        table.add_row(
            str(j.id)[:8],
            f"[{style}]{j.state.value}[/{style}]",
            f"{j.progress:.0%}",
            j.request.input_path.name if j.request.input_path else (j.request.media_id or "?"),
            j.request.target_lang,
            j.created_at.strftime("%Y-%m-%d %H:%M"),
        )
    Console().print(table)


@jobs_app.command("show")
@guarded
def show(
    ctx: typer.Context,
    job_id: Annotated[str, typer.Argument(help="Job id or unique prefix.")],
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Show one job in detail."""
    manager = _manager(ctx)
    job = manager.get(resolve_job_id(manager, job_id))
    if as_json:
        typer.echo(job.model_dump_json(indent=2))
        return
    console = Console()
    stage = job.stage.value if job.stage else "-"
    console.print(f"[bold]{job.id}[/bold]  {job.state.value}  {job.progress:.0%}  stage={stage}")
    if job.detection:
        console.print(f"detected: {job.detection.language} ({job.detection.confidence:.0%})")
    if job.error:
        console.print(f"[red]error[/red] ({job.error.code.value}): {job.error.message}")
    for a in job.artifacts:
        console.print(f"  {a.kind.value:<12} {a.path}")


@jobs_app.command("cancel")
@guarded
def cancel(ctx: typer.Context, job_id: Annotated[str, typer.Argument()]) -> None:
    """Cancel a queued or stale job. (Running jobs: press Ctrl-C in their terminal.)"""
    manager = _manager(ctx)
    job = manager.cancel(resolve_job_id(manager, job_id))
    Console().print(f"job {str(job.id)[:8]} is {job.state.value}")


@jobs_app.command("resume")
@guarded
def resume(
    ctx: typer.Context,
    job_id: Annotated[str, typer.Argument()],
    output: Annotated[Path | None, typer.Option("--output", "-o")] = None,
) -> None:
    """Resume an interrupted, failed or cancelled job from its checkpoints."""
    manager = _manager(ctx)
    job_uuid = resolve_job_id(manager, job_id)
    console = Console()
    manager.resume(job_uuid)
    final = follow(manager, job_uuid, console, lambda d, c: "")  # already confirmed on first run
    raise_for_job(final)
    request_input = final.request.input_path
    deliver(final, output or (request_input.parent if request_input else Path.cwd()), console)
