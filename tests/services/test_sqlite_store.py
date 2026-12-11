from pathlib import Path
from uuid import uuid4

import pytest

from scenshop.domain.events import StageProgress, StateChanged
from scenshop.domain.jobs import DubRequest, Job, JobState, OutputSelection
from scenshop.domain.stages import Stage
from scenshop.services.stores.sqlite import SqliteJobStore


@pytest.fixture
def store(tmp_path: Path):
    s = SqliteJobStore(tmp_path / "db" / "jobs.db")
    yield s
    s.close()


def make_job() -> Job:
    request = DubRequest(input_path=Path("a.wav"), outputs=OutputSelection(subtitles=True))
    return Job(request=request)


def test_create_get_update_roundtrip(store: SqliteJobStore) -> None:
    job = make_job()
    store.create(job)
    assert store.get(job.id) == job
    job.state = JobState.RUNNING
    job.progress = 0.5
    store.update(job)
    got = store.get(job.id)
    assert got is not None
    assert (got.state, got.progress) == (JobState.RUNNING, 0.5)
    assert store.get(uuid4()) is None


def test_list_is_newest_first_and_filters_by_state(store: SqliteJobStore) -> None:
    jobs = [make_job() for _ in range(3)]
    for j in jobs:
        store.create(j)
    jobs[0].state = JobState.FAILED
    store.update(jobs[0])
    assert [j.id for j in store.list_jobs()] == [j.id for j in reversed(jobs)]
    assert [j.id for j in store.list_jobs(state=JobState.FAILED)] == [jobs[0].id]
    assert len(store.list_jobs(limit=2)) == 2


def test_event_sequence_is_monotonic_per_job(store: SqliteJobStore) -> None:
    a, b = make_job(), make_job()
    for j in (a, b):
        store.create(j)
    seqs_a = [store.append_event(StateChanged(job_id=a.id, state=JobState.QUEUED)).seq]
    seqs_b = [store.append_event(StateChanged(job_id=b.id, state=JobState.QUEUED)).seq]
    seqs_a.append(
        store.append_event(
            StageProgress(
                job_id=a.id,
                stage=Stage.PROBE,
                stage_index=0,
                stage_count=3,
                progress=0.1,
                overall=0.0,
            )
        ).seq
    )
    assert seqs_a == [1, 2]
    assert seqs_b == [1]
    assert [e.seq for e in store.events_since(a.id)] == [1, 2]
    assert [e.seq for e in store.events_since(a.id, after_seq=1)] == [2]
    assert store.events_since(a.id, after_seq=2) == []


def test_mark_interrupted_only_touches_active_jobs(store: SqliteJobStore) -> None:
    states = [JobState.QUEUED, JobState.RUNNING, JobState.AWAITING_CONFIRMATION, JobState.SUCCEEDED]
    jobs = []
    for state in states:
        j = make_job()
        j.state = state
        store.create(j)
        jobs.append(j)
    interrupted = store.mark_interrupted()
    assert set(interrupted) == {j.id for j in jobs[:3]}
    reloaded = [store.get(j.id) for j in jobs]
    assert None not in reloaded
    final = {j.id: r.state for j, r in zip(jobs, reloaded, strict=True) if r}
    assert final[jobs[3].id] is JobState.SUCCEEDED
    assert all(final[j.id] is JobState.INTERRUPTED for j in jobs[:3])


def test_delete_removes_job_and_events(store: SqliteJobStore) -> None:
    job = make_job()
    store.create(job)
    store.append_event(StateChanged(job_id=job.id, state=JobState.QUEUED))
    assert store.delete(job.id) is True
    assert store.get(job.id) is None
    assert store.events_since(job.id) == []
    assert store.delete(job.id) is False
