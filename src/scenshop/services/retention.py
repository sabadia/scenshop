"""Retention: remove old jobs and uploaded media (ADR 0005/0006: nothing lingers by accident).

A job directory holds the work files, outputs and transcript checkpoints. Only jobs that are done
(succeeded, failed, cancelled or interrupted) are ever removed. Uploaded media goes when no job
that still exists refers to it. Files a user registered from their own disk are never touched, only
the registry entry. The cloning audit log is a record of consent, so purging never deletes it.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import Job, JobState
from scenshop.services.job_manager import JobManager
from scenshop.services.media_registry import MediaRegistry

_AGE = re.compile(r"^(\d+)\s*([mhdw])$")
_UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_DONE = {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED, JobState.INTERRUPTED}
LIMIT = 100_000


def parse_age(text: str) -> timedelta:
    """``30m``, ``12h``, ``7d`` or ``2w``."""
    match = _AGE.match(text.strip().lower())
    if not match:
        msg = f"expected an age like 12h, 7d or 2w, got {text!r}"
        raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
    return timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})


@dataclass
class PurgeReport:
    jobs: int = 0
    media: int = 0
    bytes_freed: int = 0
    dry_run: bool = False

    @property
    def nothing(self) -> bool:
        return self.jobs == 0 and self.media == 0


def folder_size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def purge(
    manager: JobManager,
    registry: MediaRegistry,
    *,
    older_than: timedelta | None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> PurgeReport:
    """Remove finished jobs not touched for ``older_than`` (``None`` means every finished job),
    then uploaded media nothing refers to any more."""
    now = now or datetime.now(UTC)
    cutoff = None if older_than is None else now - older_than
    jobs = manager.list_jobs(limit=LIMIT)
    report = PurgeReport(dry_run=dry_run)
    kept: list[Job] = []
    for job in jobs:
        expired = job.state in _DONE and (cutoff is None or job.updated_at < cutoff)
        if not expired:
            kept.append(job)
            continue
        folder = manager.settings.jobs_dir / str(job.id)
        report.bytes_freed += folder_size(folder) if folder.is_dir() else 0
        report.jobs += 1
        if not dry_run:
            manager.delete(job.id)
    _purge_media(manager, registry, kept, cutoff, report, dry_run)
    return report


def _purge_media(
    manager: JobManager,
    registry: MediaRegistry,
    kept: list[Job],
    cutoff: datetime | None,
    report: PurgeReport,
    dry_run: bool,
) -> None:
    by_path: dict[Path, list[Job]] = {}
    for job in kept:
        if job.request.input_path is not None:
            by_path.setdefault(job.request.input_path.resolve(), []).append(job)
    drop_after_success = manager.settings.retention.delete_media_on_success
    for record in registry.records():
        users = by_path.get(record.path.resolve(), [])
        if any(job.state not in _DONE for job in users):
            continue  # a job is still using it
        if users:
            # finished jobs refer to it: only the opt-in rule may remove it (no re-render later)
            if not (drop_after_success and all(j.state is JobState.SUCCEEDED for j in users)):
                continue
        elif cutoff is not None and record.created_at >= cutoff:
            continue
        report.media += 1
        if record.source == "upload":
            report.bytes_freed += record.size_bytes
        if not dry_run:
            registry.delete(record.id)


def sweep_expired(manager: JobManager, registry: MediaRegistry) -> PurgeReport:
    """The automatic cleanup: apply ``retention.days`` (off when it is ``None``)."""
    days = manager.settings.retention.days
    if days is None:
        return PurgeReport()
    return purge(manager, registry, older_than=timedelta(days=days))
