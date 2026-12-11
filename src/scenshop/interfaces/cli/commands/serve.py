"""``scenshop serve``: run the REST API."""

from typing import Annotated

import typer
from pydantic import SecretStr

from scenshop.interfaces.cli.errors import guarded
from scenshop.interfaces.cli.state import get_state


@guarded
def serve(
    ctx: typer.Context,
    host: Annotated[str | None, typer.Option(help="Interface to bind (default 127.0.0.1).")] = None,
    port: Annotated[int | None, typer.Option(help="Port to listen on (default 8765).")] = None,
    api_key: Annotated[
        str | None,
        typer.Option(
            envvar="SCENSHOP_API__API_KEY",
            help="Require this X-API-Key. Prefer the env var: flags show up in `ps`.",
        ),
    ] = None,
    allow_local_paths: Annotated[
        bool, typer.Option(help="Let clients register files that already exist on this machine.")
    ] = False,
) -> None:
    """Start the REST API (OpenAPI docs at /docs). Non-loopback binds require an API key."""
    import uvicorn

    from scenshop.interfaces.api.app import create_app

    settings = get_state(ctx).settings
    updates: dict[str, object] = {}
    if host is not None:
        updates["host"] = host
    if port is not None:
        updates["port"] = port
    if api_key:
        updates["api_key"] = SecretStr(api_key)
    if allow_local_paths:
        updates["allow_local_paths"] = True
    settings = settings.model_copy(update={"api": settings.api.model_copy(update=updates)})
    app = create_app(settings)  # raises on an unsafe bind before anything starts
    uvicorn.run(
        app,
        host=settings.api.host,
        port=settings.api.port,
        log_level="warning",
        access_log=False,  # request lines can carry job ids; Logfire/FastAPI spans cover tracing
    )
