"""Root Typer application."""

from typing import Annotated

import typer

from scenshop import __version__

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
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version."),
    ] = False,
) -> None:
    """Scenshop command line interface."""
