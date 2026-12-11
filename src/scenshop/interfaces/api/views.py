"""Convert internal models to public ones (strip server paths, add download URLs)."""

import re
from typing import Any
from uuid import UUID

from scenshop.domain.errors import ErrorInfo
from scenshop.domain.events import ArtifactReady, JobFailed, ProgressEvent
from scenshop.domain.jobs import Artifact, Job
from scenshop.interfaces.api.schemas import (
    ArtifactView,
    JobRequestView,
    JobView,
    PublicArtifactReady,
)

_POSIX_PATH = re.compile(r"(?<![\w:/.])(?:/[^\s:'\"|,;()<>]+){2,}")
_WINDOWS_PATH = re.compile(r"[A-Za-z]:\\[^\s:'\"|,;()<>]+")


def redact_paths(text: str) -> str:
    """Hide server file paths that tool errors (ffmpeg, file lookups) sometimes quote."""
    return _WINDOWS_PATH.sub("<path>", _POSIX_PATH.sub("<path>", text))


def public_error(error: ErrorInfo | None) -> ErrorInfo | None:
    if error is None:
        return None
    return error.model_copy(update={"message": redact_paths(error.message)})


def artifact_view(job_id: UUID, artifact: Artifact) -> ArtifactView:
    return ArtifactView(
        id=artifact.id,
        kind=artifact.kind,
        filename=artifact.filename,
        mime_type=artifact.mime_type,
        language=artifact.language,
        size_bytes=artifact.size_bytes,
        url=f"/v1/jobs/{job_id}/artifacts/{artifact.id}",
    )


def job_view(job: Job) -> JobView:
    request = JobRequestView.model_validate(job.request.model_dump(exclude={"input_path"}))
    return JobView(
        id=job.id,
        request=request,
        state=job.state,
        stage=job.stage,
        progress=job.progress,
        detection=job.detection,
        artifacts=[artifact_view(job.id, a) for a in job.artifacts],
        cost=job.cost,
        error=public_error(job.error),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def public_event(event: ProgressEvent) -> dict[str, Any]:
    if isinstance(event, ArtifactReady):
        public = PublicArtifactReady(
            job_id=event.job_id,
            seq=event.seq,
            ts=event.ts,
            artifact=artifact_view(event.job_id, event.artifact),
        )
        return public.model_dump(mode="json")
    if isinstance(event, JobFailed):
        return event.model_copy(update={"error": public_error(event.error)}).model_dump(mode="json")
    return event.model_dump(mode="json")
