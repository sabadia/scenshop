"""Convert internal models to public ones (strip server paths, add download URLs)."""

from typing import Any
from uuid import UUID

from scenshop.domain.events import ArtifactReady, ProgressEvent
from scenshop.domain.jobs import Artifact, Job
from scenshop.interfaces.api.schemas import (
    ArtifactView,
    JobRequestView,
    JobView,
    PublicArtifactReady,
)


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
        error=job.error,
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
    return event.model_dump(mode="json")
