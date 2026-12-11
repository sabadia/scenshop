"""Media upload, registration and inspection."""

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response, UploadFile

from scenshop.interfaces.api.deps import AppContainer, Registry
from scenshop.interfaces.api.errors import PROBLEM_JSON  # noqa: F401
from scenshop.interfaces.api.schemas import (
    InspectView,
    MediaInfoView,
    MediaView,
    RegisterMedia,
)
from scenshop.services.inspect_service import InspectService
from scenshop.services.media_registry import MediaRecord
from scenshop.services.providers_factory import build_stt

router = APIRouter(prefix="/media", tags=["media"])

_CHUNK = 1024 * 1024


def media_view(record: MediaRecord) -> MediaView:
    return MediaView(
        id=record.id,
        filename=record.filename,
        size_bytes=record.size_bytes,
        created_at=record.created_at,
        source=record.source,
    )


@router.post("", status_code=201, summary="Upload a media file (multipart, streamed to disk)")
async def upload_media(file: UploadFile, registry: Registry, response: Response) -> MediaView:
    session = registry.begin_upload(file.filename)
    try:
        while chunk := await file.read(_CHUNK):
            session.write(chunk)
        record = session.commit()
    except BaseException:
        session.abort()
        raise
    response.headers["Location"] = f"/v1/media/{record.id}"
    return media_view(record)


@router.post(":register", status_code=201, summary="Reference a file already on the server")
def register_media(body: RegisterMedia, registry: Registry, response: Response) -> MediaView:
    record = registry.register_path(body.path)
    response.headers["Location"] = f"/v1/media/{record.id}"
    return media_view(record)


@router.get("/{media_id}", summary="Describe an uploaded or registered file")
def get_media(media_id: str, registry: Registry) -> MediaView:
    return media_view(registry.get(media_id))


@router.delete("/{media_id}", status_code=204, summary="Forget a file (uploaded bytes are deleted)")
def delete_media(media_id: str, registry: Registry) -> Response:
    registry.delete(media_id)
    return Response(status_code=204)


@router.post("/{media_id}/inspect", summary="Probe streams and optionally detect the language")
def inspect_media(
    media_id: str,
    registry: Registry,
    container: AppContainer,
    detect: Annotated[bool, Query(description="Also identify the spoken language")] = False,
) -> InspectView:
    record = registry.get(media_id)
    stt = build_stt(container.settings, container) if detect else None
    result = InspectService(container.media_toolkit).inspect(record.path, stt=stt)
    info = MediaInfoView.model_validate(result.media.model_dump(exclude={"path"}))
    return InspectView(media_id=record.id, info=info, detection=result.detection)


_ = Request
