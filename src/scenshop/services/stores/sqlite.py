"""SQLite implementation of :class:`~scenshop.ports.store.JobStore`."""

import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from pydantic import TypeAdapter

from scenshop.domain.events import ProgressEvent
from scenshop.domain.jobs import Job, JobState

_EVENT = TypeAdapter(ProgressEvent)
_ACTIVE = (JobState.QUEUED, JobState.PROBING, JobState.AWAITING_CONFIRMATION, JobState.RUNNING)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created_at DESC);
CREATE TABLE IF NOT EXISTS events (
    job_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (job_id, seq)
);
"""


class SqliteJobStore:
    """Thread-safe (one lock, short transactions); WAL so readers never block the writer."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def create(self, job: Job) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO jobs(id, state, created_at, data) VALUES (?, ?, ?, ?)",
                (str(job.id), job.state.value, job.created_at.isoformat(), job.model_dump_json()),
            )

    def get(self, job_id: UUID) -> Job | None:
        with (
            self._lock,
            closing(self._conn.execute("SELECT data FROM jobs WHERE id=?", (str(job_id),))) as cur,
        ):
            row = cur.fetchone()
        return Job.model_validate_json(row[0]) if row else None

    def update(self, job: Job) -> None:
        job.updated_at = datetime.now(UTC)
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET state=?, data=? WHERE id=?",
                (job.state.value, job.model_dump_json(), str(job.id)),
            )

    def list_jobs(self, *, state: JobState | None = None, limit: int = 50) -> list[Job]:
        sql = "SELECT data FROM jobs"
        args: list[object] = []
        if state is not None:
            sql += " WHERE state=?"
            args.append(state.value)
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(limit)
        with self._lock, closing(self._conn.execute(sql, args)) as cur:
            return [Job.model_validate_json(r[0]) for r in cur.fetchall()]

    def delete(self, job_id: UUID) -> bool:
        with self._lock:
            self._conn.execute("DELETE FROM events WHERE job_id=?", (str(job_id),))
            cur = self._conn.execute("DELETE FROM jobs WHERE id=?", (str(job_id),))
            return cur.rowcount > 0

    def append_event(self, event: ProgressEvent) -> ProgressEvent:
        job_id = str(event.job_id)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) FROM events WHERE job_id=?", (job_id,)
                ).fetchone()
                stored = event.model_copy(update={"seq": row[0] + 1})
                self._conn.execute(
                    "INSERT INTO events(job_id, seq, data) VALUES (?, ?, ?)",
                    (job_id, stored.seq, stored.model_dump_json()),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return stored

    def events_since(self, job_id: UUID, after_seq: int = 0) -> list[ProgressEvent]:
        with (
            self._lock,
            closing(
                self._conn.execute(
                    "SELECT data FROM events WHERE job_id=? AND seq>? ORDER BY seq",
                    (str(job_id), after_seq),
                )
            ) as cur,
        ):
            return [_EVENT.validate_json(r[0]) for r in cur.fetchall()]

    def mark_interrupted(self, *, updated_before: datetime | None = None) -> list[UUID]:
        marks = ",".join("?" for _ in _ACTIVE)
        with self._lock:
            with closing(
                self._conn.execute(
                    f"SELECT data FROM jobs WHERE state IN ({marks})",  # noqa: S608
                    [s.value for s in _ACTIVE],
                )
            ) as cur:
                jobs = [Job.model_validate_json(r[0]) for r in cur.fetchall()]
            if updated_before is not None:
                jobs = [j for j in jobs if j.updated_at < updated_before]
            for job in jobs:
                job.state = JobState.INTERRUPTED
                self.update(job)
        return [j.id for j in jobs]
