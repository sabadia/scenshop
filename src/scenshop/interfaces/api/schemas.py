"""Public request/response models. Nothing here exposes a server-side file path."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from scenshop.domain.editing import LineEdit
from scenshop.domain.errors import ErrorInfo
from scenshop.domain.events import AwaitingConfirmation, JobFailed, StageProgress, StateChanged
from scenshop.domain.jobs import ArtifactKind, CostEstimate, DubOptions, JobState
from scenshop.domain.language import LanguageCode, LanguageDetection
from scenshop.domain.media import Stream
from scenshop.domain.stages import Stage

# ---- errors ---------------------------------------------------------------------------------


class FieldProblem(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    """RFC 9457 problem details with a stable machine-readable ``code``."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    code: str
    retryable: bool = False
    errors: list[FieldProblem] | None = None


# ---- system ---------------------------------------------------------------------------------


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    version: str


class LanguageView(BaseModel):
    code: str
    name: str


class VoiceView(BaseModel):
    id: str = Field(description="Pass this as `voice` when creating a job.")
    name: str
    language: str
    provider: str
    gender: str | None = None


# ---- media ----------------------------------------------------------------------------------


class MediaView(BaseModel):
    id: str
    filename: str
    size_bytes: int
    created_at: datetime
    source: Literal["upload", "local"]


class RegisterMedia(BaseModel):
    path: str = Field(description="Path on the server; only honoured when local paths are allowed.")


class MediaInfoView(BaseModel):
    container: str
    duration_s: float | None = None
    size_bytes: int = 0
    bit_rate: int | None = None
    streams: list[Stream] = []


class InspectView(BaseModel):
    media_id: str
    info: MediaInfoView
    detection: LanguageDetection | None = None


# ---- jobs -----------------------------------------------------------------------------------


class JobCreate(DubOptions):
    media_id: str = Field(description="Id returned by the media upload or register endpoint.")


class JobRequestView(DubOptions):
    media_id: str | None = None


class ArtifactView(BaseModel):
    id: str
    kind: ArtifactKind
    filename: str
    mime_type: str
    language: LanguageCode | None = None
    size_bytes: int = 0
    url: str = Field(description="Relative URL to download the file (supports Range requests).")


class JobView(BaseModel):
    id: UUID
    request: JobRequestView
    state: JobState
    stage: Stage | None = None
    progress: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    detection: LanguageDetection | None = None
    artifacts: list[ArtifactView] = []
    cost: CostEstimate = CostEstimate()
    error: ErrorInfo | None = None
    created_at: datetime
    updated_at: datetime


class ConfirmBody(BaseModel):
    source_lang: LanguageCode | None = Field(
        default=None, description="Override the detected language; omit to accept it."
    )


class TranscriptEdit(BaseModel):
    lines: Annotated[list[LineEdit], Field(min_length=1, max_length=5000)]


class RerenderBody(BaseModel):
    voice: Annotated[str, Field(min_length=1, max_length=200)] | None = Field(
        default=None, description="Use this voice for every speaker; omit to keep the current one."
    )


class PublicArtifactReady(BaseModel):
    job_id: UUID
    seq: int
    ts: datetime
    type: Literal["artifact_ready"] = "artifact_ready"
    artifact: ArtifactView


PublicEvent = Annotated[
    StageProgress | StateChanged | AwaitingConfirmation | PublicArtifactReady | JobFailed,
    Field(discriminator="type"),
]
