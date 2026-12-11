"""``scenshop models ls|pull|rm``: manage the local model files providers download."""

from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from scenshop.domain.models import ModelInfo
from scenshop.interfaces.cli.errors import guarded
from scenshop.interfaces.cli.state import get_state
from scenshop.services.models import MANAGED_PROVIDERS, ModelManager

models_app = typer.Typer(help="Manage local model files.", no_args_is_help=True)


def human_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"  # pragma: no cover


def render(models: list[ModelInfo], console: Console) -> None:
    table = Table(title="Local models")
    for column in ("provider", "model", "installed", "size", "location"):
        table.add_column(column)
    for m in models:
        mark = "[green]yes[/green]" if m.installed else "[dim]no[/dim]"
        size = human_size(m.size_bytes) if m.size_bytes else "?"
        note = "" if m.managed else " (yours, never deleted)"
        table.add_row(m.provider, m.name, mark, size, f"{m.path}{note}")
    console.print(table)


def _manager(ctx: typer.Context) -> ModelManager:
    state = get_state(ctx)
    return ModelManager(state.settings, state.container.hardware)


@models_app.command("ls")
@guarded
def ls(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    """List the models providers use and whether they are on disk."""
    models = _manager(ctx).installed_and_missing()
    if as_json:
        typer.echo("[" + ",".join(m.model_dump_json() for m in models) + "]")
    else:
        render(models, Console())


@models_app.command("pull")
@guarded
def pull(
    ctx: typer.Context,
    provider: Annotated[str, typer.Argument(help=f"One of: {', '.join(MANAGED_PROVIDERS)}.")],
) -> None:
    """Download (and verify) a provider's models ahead of time."""
    console = Console()
    with console.status(f"fetching {provider} models…") as status:
        models = _manager(ctx).pull(provider, lambda f, m=None: status.update(m or "working…"))
    render(models, console)


@models_app.command("rm")
@guarded
def rm(
    ctx: typer.Context,
    provider: Annotated[str, typer.Argument(help=f"One of: {', '.join(MANAGED_PROVIDERS)}.")],
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Do not ask first.")] = False,
) -> None:
    """Delete a provider's downloaded models (files you supplied yourself are never touched)."""
    if not yes:
        typer.confirm(f"Delete the downloaded {provider} models?", abort=True)
    freed = _manager(ctx).remove(provider)
    typer.echo(f"freed {human_size(freed)}")
