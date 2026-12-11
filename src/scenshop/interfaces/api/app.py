"""FastAPI application factory."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

from anyio import to_thread
from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from scenshop import __version__
from scenshop.config.settings import Settings, load_settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.interfaces.api.deps import require_api_key
from scenshop.interfaces.api.errors import install_handlers
from scenshop.interfaces.api.limits import BodyLimitMiddleware
from scenshop.interfaces.api.routers import jobs, media, system
from scenshop.interfaces.api.schemas import Problem
from scenshop.observability.asgi import RequestSpans
from scenshop.observability.logging import setup as setup_logging
from scenshop.services.container import Container
from scenshop.services.media_registry import MediaRegistry
from scenshop.services.retention import sweep_expired

log = logging.getLogger(__name__)


def enforce_bind_policy(settings: Settings) -> None:
    """Refuse to listen beyond loopback without an API key."""
    api = settings.api
    if not api.is_loopback and api.api_key is None:
        msg = (
            f"refusing to bind {api.host} without an API key; set SCENSHOP_API__API_KEY "
            "(or pass --api-key), or bind to 127.0.0.1"
        )
        raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)


SWEEP_EVERY_S = 3600.0


async def _sweep_forever(box: Container, registry: MediaRegistry) -> None:
    """Apply the retention policy now and then; a failed sweep never takes the server down."""
    while True:
        try:
            await to_thread.run_sync(sweep_expired, box.job_manager, registry)
        except Exception as exc:
            log.warning("retention sweep failed (%s)", type(exc).__name__)
        await asyncio.sleep(SWEEP_EVERY_S)


def _operation_id(route: APIRoute) -> str:
    return route.name  # unique function names give clean Dart method names


def create_app(settings: Settings | None = None, *, container: Container | None = None) -> FastAPI:
    settings = settings or load_settings()
    enforce_bind_policy(settings)
    owned = container is None
    box = container or Container(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        settings.ensure_dirs()
        setup_logging("api", settings, console=False)
        app.state.container = box
        app.state.media_registry = MediaRegistry(settings)
        box.job_manager.start(recover="all")
        sweeper = asyncio.create_task(_sweep_forever(box, app.state.media_registry))
        try:
            yield
        finally:
            sweeper.cancel()
            if owned:
                box.close()
            else:
                box.job_manager.shutdown()

    app = FastAPI(
        title="Scenshop API",
        version=__version__,
        summary="Detect, translate and dub video and audio.",
        description="Jobs run asynchronously; follow them with the SSE events endpoint.",
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
        # FastAPI's built-in OpenTelemetry would pick up the Logfire provider and record raw
        # exception messages and full URLs. RequestSpans is the only request telemetry (ADR 0005).
        telemetry={
            "tracing": False,
            "metrics": False,
            "logs": False,
            "operation_spans": False,
            "auto_configure": False,
        },
    )
    app.add_middleware(  # inside CORS, so even a 413 carries the CORS headers
        BodyLimitMiddleware, upload_limit_bytes=settings.api.max_upload_mb * 1024 * 1024
    )
    if settings.api.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.api.cors_origins,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["Location", "Content-Range"],
        )
    app.add_middleware(RequestSpans)  # outermost: also times rejected and oversized requests
    install_handlers(app)

    problem_responses: dict[int | str, dict[str, Any]] = {
        code: {"model": Problem, "description": "Problem details"}
        for code in (401, 403, 404, 409, 413, 422)
    }
    v1 = APIRouter(prefix="/v1", responses=problem_responses)
    v1.include_router(system.public)
    secured = APIRouter(dependencies=[Depends(require_api_key)])
    secured.include_router(system.protected)
    secured.include_router(media.router)
    secured.include_router(jobs.router)
    v1.include_router(secured)
    app.include_router(v1)
    return app
