"""Progress events: the contract between the engine, the CLI renderer and the SSE stream."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from scenshop.domain.errors import ErrorInfo
from scenshop.domain.jobs import Artifact, CostEstimate, JobState
from scenshop.domain.language import LanguageDetection
from scenshop.domain.stages import Stage

Fraction = Annotated[float, Field(ge=0.0, le=1.0)]


def _now() -> datetime:
    return datetime.now(UTC)


class EventBase(BaseModel):
    job_id: UUID
    seq: Annotated[int, Field(ge=0)] = 0  # assigned monotonically by the event store
    ts: datetime = Field(default_factory=_now)


class StageProgress(EventBase):
    type: Literal["stage_progress"] = "stage_progress"
    stage: Stage
    stage_index: Annotated[int, Field(ge=0)]
    stage_count: Annotated[int, Field(ge=1)]
    progress: Fraction
    overall: Fraction
    message: str | None = None
    eta_s: Annotated[float, Field(ge=0.0)] | None = None


class StateChanged(EventBase):
    type: Literal["state_changed"] = "state_changed"
    state: JobState


class AwaitingConfirmation(EventBase):
    type: Literal["awaiting_confirmation"] = "awaiting_confirmation"
    detection: LanguageDetection
    cost_estimate: CostEstimate = CostEstimate()


class ArtifactReady(EventBase):
    type: Literal["artifact_ready"] = "artifact_ready"
    artifact: Artifact


class JobFailed(EventBase):
    type: Literal["failed"] = "failed"
    error: ErrorInfo


ProgressEvent = Annotated[
    StageProgress | StateChanged | AwaitingConfirmation | ArtifactReady | JobFailed,
    Field(discriminator="type"),
]
