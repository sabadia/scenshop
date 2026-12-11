"""Port for job and event persistence."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from scenshop.domain.events import ProgressEvent
from scenshop.domain.jobs import Job, JobState


class JobStore(Protocol):
    def create(self, job: Job) -> None: ...

    def get(self, job_id: UUID) -> Job | None: ...

    def update(self, job: Job) -> None: ...

    def list_jobs(self, *, state: JobState | None = None, limit: int = 50) -> list[Job]:
        """Most recent first."""
        ...

    def delete(self, job_id: UUID) -> bool: ...

    def append_event(self, event: ProgressEvent) -> ProgressEvent:
        """Persist ``event`` with the next monotonic ``seq`` for its job; return it with ``seq``."""
        ...

    def events_since(self, job_id: UUID, after_seq: int = 0) -> list[ProgressEvent]:
        """Events with ``seq > after_seq`` in order."""
        ...

    def mark_interrupted(self, *, updated_before: datetime | None = None) -> list[UUID]:
        """Flip active jobs (optionally only those idle since ``updated_before``) to interrupted."""
        ...
