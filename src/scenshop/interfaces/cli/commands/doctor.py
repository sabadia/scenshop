"""``scenshop doctor``."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from scenshop.interfaces.cli.render import render_report
from scenshop.interfaces.cli.state import get_state
from scenshop.services.system import build_report, write_bundle


def doctor(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
    bundle: Annotated[
        Path | None,
        typer.Option("--bundle", help="Write a diagnostics zip (no media, no text) to this path."),
    ] = None,
) -> None:
    """Show detected hardware, provider availability and what a job would use."""
    state = get_state(ctx)
    report = build_report(state.settings, state.container.hardware)
    if as_json:
        typer.echo(report.model_dump_json(indent=2))
    else:
        render_report(report, Console())
    if bundle is not None:
        path = write_bundle(report, state.settings, bundle)
        typer.echo(f"diagnostics bundle written to {path}", err=True)
