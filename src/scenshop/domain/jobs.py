"""Job request/response models shared by the CLI and the API."""

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, model_validator

from scenshop.domain.errors import ErrorCode, ErrorInfo
from scenshop.domain.language import LanguageCode, LanguageDetection
from scenshop.domain.stages import Stage


class ContentRating(StrEnum):
    GENERAL = "general"
    ADULT = "adult"


class Profile(StrEnum):
    HYBRID = "hybrid"
    LOCAL = "local"
    CLOUD = "cloud"


class SubtitleFormat(StrEnum):
    SRT = "srt"
    VTT = "vtt"


class JobState(StrEnum):
    QUEUED = "queued"
    PROBING = "probing"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"

    @property
    def is_terminal(self) -> bool:
        return self in {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}


class OutputSelection(BaseModel):
    dub_audio: bool = False
    subtitles: bool = False


class ProviderOverrides(BaseModel):
    """Explicit provider names; ``None`` lets hardware/profile selection decide."""

    stt: str | None = None
    diarization: str | None = None
    separation: str | None = None
    translation: str | None = None
    tts: str | None = None


class DubOptions(BaseModel):
    """What to produce and how: everything about a job except which file it runs on."""

    outputs: OutputSelection
    target_lang: LanguageCode = "en"
    source_lang: LanguageCode | None = None  # None = auto-detect
    auto_confirm: bool = False
    keep_original_audio: bool = True
    # default_factory keeps the literal out of the OpenAPI schema: code generators (Dart) cannot
    # always render an enum-list default as a constant, and clients may simply omit the field.
    subtitle_formats: list[SubtitleFormat] = Field(
        default_factory=lambda: [SubtitleFormat.SRT], description="Defaults to [srt]."
    )
    embed_subtitles: bool = True
    source_subtitles: bool = False  # also write subtitles in the detected source language
    content_rating: ContentRating = ContentRating.GENERAL
    profile: Profile | None = None
    providers: ProviderOverrides = ProviderOverrides()
    voice: str | None = None
    clone_voice: bool = False
    consent_acknowledged: bool = False
    max_cost_usd: Annotated[float, Field(ge=0.0)] | None = None
    glossary: dict[str, str] = {}  # source term -> required target rendering

    @model_validator(mode="after")
    def _validate_options(self) -> Self:
        if not (self.outputs.dub_audio or self.outputs.subtitles):
            msg = "request at least one output: dub_audio and/or subtitles"
            raise ValueError(msg)
        if self.source_lang is not None and self.source_lang == self.target_lang:
            msg = "source and target language are identical"
            raise ValueError(msg)
        if self.clone_voice:
            if self.content_rating == ContentRating.ADULT:
                msg = (
                    ErrorCode.CLONING_NOT_ALLOWED.value
                    + ": voice cloning is disabled for adult jobs"
                )
                raise ValueError(msg)
            if not self.consent_acknowledged:
                msg = "voice cloning requires explicit consent (consent_acknowledged=true)"
                raise ValueError(msg)
        return self


class DubRequest(DubOptions):
    """A job as the engine runs it: the options plus the file."""

    media_id: str | None = None  # API: id returned by upload/register
    input_path: Path | None = None  # resolved file (CLI, or the API after resolving media_id)

    @model_validator(mode="after")
    def _validate_media(self) -> Self:
        if self.media_id is None and self.input_path is None:
            msg = "provide media_id or input_path"
            raise ValueError(msg)
        return self


class CostLine(BaseModel):
    provider: str
    unit: str
    quantity: float
    usd: float


class CostEstimate(BaseModel):
    lines: list[CostLine] = []

    @property
    def total_usd(self) -> float:
        return round(sum(line.usd for line in self.lines), 6)


class ArtifactKind(StrEnum):
    DUBBED_MEDIA = "dubbed_media"
    DUB_AUDIO = "dub_audio"
    SUBTITLES = "subtitles"
    TRANSCRIPT = "transcript"
    REPORT = "report"


class Artifact(BaseModel):
    id: str
    kind: ArtifactKind
    filename: str
    path: Path
    mime_type: str
    language: LanguageCode | None = None
    size_bytes: Annotated[int, Field(ge=0)] = 0


def _now() -> datetime:
    return datetime.now(UTC)


class Job(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    request: DubRequest
    state: JobState = JobState.QUEUED
    stage: Stage | None = None
    progress: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    detection: LanguageDetection | None = None
    artifacts: list[Artifact] = []
    cost: CostEstimate = CostEstimate()
    error: ErrorInfo | None = None
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)
