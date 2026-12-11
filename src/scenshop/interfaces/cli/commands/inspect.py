"""``scenshop inspect``."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from scenshop.interfaces.cli.errors import guarded
from scenshop.interfaces.cli.render import render_media
from scenshop.interfaces.cli.state import get_state
from scenshop.services.inspect_service import InspectService


@guarded
def inspect(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="Video or audio file.", exists=False)],
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    """Show container and stream details of a media file."""
    state = get_state(ctx)
    result = InspectService(state.container.media_toolkit).inspect(file)
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        render_media(result.media, Console())
