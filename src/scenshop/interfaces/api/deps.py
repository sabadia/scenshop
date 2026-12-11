"""Request-scoped dependencies: services from app state and API-key authentication."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import Job
from scenshop.services.container import Container
from scenshop.services.job_manager import JobManager
from scenshop.services.media_registry import MediaRegistry

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Optional API key")


def container_of(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def settings_of(request: Request) -> Settings:
    return container_of(request).settings


def manager_of(request: Request) -> JobManager:
    return container_of(request).job_manager


def registry_of(request: Request) -> MediaRegistry:
    registry: MediaRegistry = request.app.state.media_registry
    return registry


def require_api_key(
    request: Request, supplied: Annotated[str | None, Security(_api_key_header)] = None
) -> None:
    """No-op without a configured key (loopback-only deployments); constant-time check otherwise."""
    secret = settings_of(request).api.api_key
    if secret is None:
        return
    expected = secret.get_secret_value()
    if not supplied or not secrets.compare_digest(supplied.encode(), expected.encode()):
        msg = "a valid X-API-Key header is required"
        raise ScenshopError(msg, code=ErrorCode.UNAUTHORIZED)


def existing_job(job_id: UUID, request: Request) -> Job:
    return manager_of(request).get(job_id)


Manager = Annotated[JobManager, Depends(manager_of)]
Registry = Annotated[MediaRegistry, Depends(registry_of)]
AppSettings = Annotated[Settings, Depends(settings_of)]
AppContainer = Annotated[Container, Depends(container_of)]
ExistingJob = Annotated[Job, Depends(existing_job)]
