"""Root Typer application: wiring only. Commands live in ``commands/``."""

from typing import Annotated

import typer

from scenshop import __version__
from scenshop.config.settings import load_settings
from scenshop.interfaces.cli.commands.doctor import doctor
from scenshop.interfaces.cli.commands.dub import dub
from scenshop.interfaces.cli.commands.inspect import inspect
from scenshop.interfaces.cli.commands.jobs import jobs_app
from scenshop.interfaces.cli.commands.models import models_app
from scenshop.interfaces.cli.commands.serve import serve
from scenshop.interfaces.cli.state import AppState
from scenshop.observability.logging import setup as setup_logging
from scenshop.services.container import Container

app = typer.Typer(
    name="scenshop",
    help="AI video and audio dubbing engine.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"scenshop {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = False,
    verbose: Annotated[
        int, typer.Option("--verbose", "-v", count=True, help="Increase log detail (-v, -vv).")
    ] = 0,
) -> None:
    """Scenshop command line interface."""
    settings = load_settings()
    setup_logging("cli", settings, verbosity=verbose)
    container = Container(settings)
    ctx.obj = AppState(settings=settings, container=container)
    ctx.call_on_close(container.close)


app.command("doctor")(doctor)
app.command("inspect")(inspect)
app.command("dub")(dub)
app.command("serve")(serve)
app.add_typer(jobs_app, name="jobs")
app.add_typer(models_app, name="models")
