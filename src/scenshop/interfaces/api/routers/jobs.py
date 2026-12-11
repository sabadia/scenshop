"""Job lifecycle, artifact download and the SSE event stream."""

from collections.abc import AsyncIterable
from pathlib import Path
from typing import Annotated

import anyio
from anyio import to_thread
from fastapi import APIRouter, Header, Query, Response
from fastapi.responses import FileResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent

from scenshop.domain.editing import EditableTranscript
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import DubRequest, JobState
from scenshop.interfaces.api.deps import AppSettings, ExistingJob, Manager, Registry
from scenshop.interfaces.api.schemas import (
    ConfirmBody,
    JobCreate,
    JobView,
    RerenderBody,
    TranscriptEdit,
)
from scenshop.interfaces.api.views import job_view, public_event

router = APIRouter(prefix="/jobs", tags=["jobs"])

KEEPALIVE_S = 15.0
POLL_S = 0.25
_SETTLED = {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED, JobState.INTERRUPTED}


@router.post("", status_code=202, summary="Start a job on an uploaded or registered file")
def create_job(
    body: JobCreate, manager: Manager, registry: Registry, response: Response
) -> JobView:
    record = registry.get(body.media_id)
    request = DubRequest.model_validate({**body.model_dump(), "input_path": record.path})
    job = manager.submit(request)
    response.headers["Location"] = f"/v1/jobs/{job.id}"
    return job_view(job)


@router.get("", summary="List jobs, newest first")
def list_jobs(
    manager: Manager,
    state: JobState | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[JobView]:
    return [job_view(j) for j in manager.list_jobs(state=state, limit=limit)]


@router.get("/{job_id}", summary="Get a job")
def get_job(job: ExistingJob) -> JobView:
    return job_view(job)


@router.delete("/{job_id}", status_code=204, summary="Delete a finished job and its files")
def delete_job(job: ExistingJob, manager: Manager) -> Response:
    manager.delete(job.id)
    return Response(status_code=204)


@router.post("/{job_id}/confirm", status_code=202, summary="Confirm (or override) the language")
def confirm_job(job: ExistingJob, manager: Manager, body: ConfirmBody | None = None) -> JobView:
    manager.confirm(job.id, body.source_lang if body else None)
    return job_view(manager.get(job.id))


@router.post("/{job_id}/cancel", status_code=202, summary="Cancel a queued or running job")
def cancel_job(job: ExistingJob, manager: Manager) -> JobView:
    return job_view(manager.cancel(job.id))


@router.post("/{job_id}/resume", status_code=202, summary="Resume an interrupted or failed job")
def resume_job(job: ExistingJob, manager: Manager) -> JobView:
    return job_view(manager.resume(job.id))


@router.get(
    "/{job_id}/transcript",
    summary="The translated lines of a finished job, for review and editing",
)
def get_transcript(job: ExistingJob, manager: Manager) -> EditableTranscript:
    return manager.transcript(job.id)


@router.put(
    "/{job_id}/transcript",
    summary="Replace the text of translated lines; call rerender to apply the changes",
)
def put_transcript(job: ExistingJob, manager: Manager, body: TranscriptEdit) -> EditableTranscript:
    return manager.edit_transcript(job.id, body.lines)


@router.post(
    "/{job_id}/rerender",
    status_code=202,
    summary="Render again from the translation, without redoing recognition or separation",
)
def rerender_job(job: ExistingJob, manager: Manager, body: RerenderBody | None = None) -> JobView:
    return job_view(manager.rerender(job.id, voice=body.voice if body else None))


@router.get(
    "/{job_id}/artifacts/{artifact_id}",
    summary="Download an output file (supports Range requests)",
    response_class=FileResponse,
)
def download_artifact(job: ExistingJob, artifact_id: str, settings: AppSettings) -> FileResponse:
    artifact = next((a for a in job.artifacts if a.id == artifact_id), None)
    if artifact is None:
        msg = "artifact not found"
        raise ScenshopError(msg, code=ErrorCode.ARTIFACT_NOT_FOUND)
    path = Path(artifact.path).resolve()
    root = (settings.jobs_dir / str(job.id)).resolve()
    if not path.is_relative_to(root) or not path.is_file():  # never serve outside the job dir
        msg = "artifact not found"
        raise ScenshopError(msg, code=ErrorCode.ARTIFACT_NOT_FOUND)
    return FileResponse(path, media_type=artifact.mime_type, filename=artifact.filename)


@router.get(
    "/{job_id}/events",
    response_class=EventSourceResponse,
    summary="Server-sent progress events (resume with Last-Event-ID)",
)
async def stream_job_events(
    job: ExistingJob,
    manager: Manager,
    last_event_id: Annotated[int | None, Header()] = None,
    after: Annotated[int | None, Query(description="Same as Last-Event-ID")] = None,
) -> AsyncIterable[ServerSentEvent]:
    last = last_event_id if last_event_id is not None else (after or 0)
    idle = 0.0
    first = True
    while True:
        # read the state first: a settled job has all of its events stored already
        current = await to_thread.run_sync(manager.get, job.id)
        events = await to_thread.run_sync(
            lambda after_seq=last: list(manager.events(job.id, after_seq, follow=False))
        )
        for event in events:
            last = event.seq
            yield ServerSentEvent(
                data=public_event(event),
                event=event.type,
                id=str(event.seq),
                retry=3000 if first else None,
            )
            first = False
            idle = 0.0
        if events:
            continue
        if current.state in _SETTLED:
            return
        await anyio.sleep(POLL_S)
        idle += POLL_S
        if idle >= KEEPALIVE_S:
            yield ServerSentEvent(comment="keep-alive")
            idle = 0.0
