"""``scenshop inspect``."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from scenshop.interfaces.cli.errors import guarded
from scenshop.interfaces.cli.render import render_detection, render_media
from scenshop.interfaces.cli.state import get_state
from scenshop.services.inspect_service import InspectService
from scenshop.services.providers_factory import build_stt


@guarded
def inspect(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="Video or audio file.", exists=False)],
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
    detect: Annotated[
        bool, typer.Option("--detect", help="Also identify the spoken language (loads a model).")
    ] = False,
) -> None:
    """Show container and stream details of a media file."""
    state = get_state(ctx)
    stt = build_stt(state.settings, state.container) if detect else None
    result = InspectService(state.container.media_toolkit).inspect(file, stt=stt)
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
    else:
        console = Console()
        render_media(result.media, console)
        if result.detection:
            render_detection(result.detection, console)
