"""JobManager with real spawned workers and fake providers (marked integration)."""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from scenshop.adapters.fakes.wav import write_silence
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import DubRequest, Job, JobState, OutputSelection
from scenshop.services.job_manager import JobManager
from scenshop.services.stores.sqlite import SqliteJobStore

pytestmark = pytest.mark.integration
TIMEOUT = 60


@pytest.fixture(autouse=True)
def fake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_PROVIDERS", "true")


@pytest.fixture
def manager(settings: Settings) -> Iterator[JobManager]:
    settings.ensure_dirs()
    store = SqliteJobStore(settings.db_path)
    mgr = JobManager(settings, store, cancel_grace_s=1.0)
    mgr.start()
    yield mgr
    mgr.shutdown(grace_s=1.0)
    store.close()


@pytest.fixture
def media(tmp_path: Path) -> Path:
    return write_silence(tmp_path / "clip.wav", 10.0)


def request(media: Path, **kw: Any) -> DubRequest:
    kw.setdefault("auto_confirm", True)
    return DubRequest(input_path=media, outputs=OutputSelection(subtitles=True), **kw)


def wait_for_event(mgr: JobManager, job: Job, predicate) -> None:
    deadline = time.monotonic() + TIMEOUT
    for event in mgr.events(job.id, poll_s=0.1):
        if predicate(event):
            return
        assert time.monotonic() < deadline, "timed out waiting for event"
    pytest.fail("job settled without the expected event")


def test_job_succeeds_with_ordered_events_and_artifacts(manager: JobManager, media: Path) -> None:
    job = manager.submit(request(media))
    done = manager.wait(job.id, TIMEOUT)
    assert done.state is JobState.SUCCEEDED
    assert done.progress == pytest.approx(1.0)
    assert {a.filename for a in done.artifacts} == {"clip.en.srt", "clip.report.json"}
    events = list(manager.events(job.id, follow=False))
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    states = [e.state for e in events if e.type == "state_changed"]
    assert states[0] is JobState.QUEUED
    assert states[-1] is JobState.SUCCEEDED
    # replay after a cursor (what an SSE Last-Event-ID reconnect does)
    tail = list(manager.events(job.id, after_seq=events[-2].seq, follow=False))
    assert [e.seq for e in tail] == [events[-1].seq]


def test_confirmation_gate_round_trip(manager: JobManager, media: Path) -> None:
    job = manager.submit(request(media, auto_confirm=False))
    wait_for_event(manager, job, lambda e: e.type == "awaiting_confirmation")
    assert manager.get(job.id).state is JobState.AWAITING_CONFIRMATION
    assert manager.get(job.id).detection is not None
    manager.confirm(job.id, "ko")
    assert manager.wait(job.id, TIMEOUT).state is JobState.SUCCEEDED


def test_confirm_in_wrong_state_is_a_conflict(manager: JobManager, media: Path) -> None:
    job = manager.submit(request(media))
    manager.wait(job.id, TIMEOUT)
    with pytest.raises(ScenshopError) as exc:
        manager.confirm(job.id)
    assert exc.value.code == ErrorCode.JOB_STATE_CONFLICT


def test_cooperative_cancel(
    manager: JobManager, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_STEP_DELAY", "0.4")
    job = manager.submit(request(media))
    wait_for_event(
        manager, job, lambda e: e.type == "stage_progress" and e.stage.value == "transcribe"
    )
    started = time.monotonic()
    manager.cancel(job.id)
    assert manager.wait(job.id, 10).state is JobState.CANCELLED
    assert time.monotonic() - started < 5


def test_uncooperative_worker_is_killed_within_five_seconds(
    manager: JobManager, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_HANG", "transcribe")
    job = manager.submit(request(media))
    wait_for_event(
        manager, job, lambda e: e.type == "stage_progress" and e.stage.value == "transcribe"
    )
    started = time.monotonic()
    manager.cancel(job.id)
    assert manager.wait(job.id, 10).state is JobState.CANCELLED
    assert time.monotonic() - started < 5


def test_failure_is_recorded_then_resume_reuses_checkpoints(
    manager: JobManager, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_FAIL", "translate")
    job = manager.submit(request(media))
    failed = manager.wait(job.id, TIMEOUT)
    assert failed.state is JobState.FAILED
    assert failed.error is not None
    assert failed.error.code == ErrorCode.PROVIDER_FAILED
    assert failed.error.stage is not None
    assert failed.error.stage.value == "translate"

    monkeypatch.delenv("SCENSHOP_FAKE_FAIL")
    manager.resume(job.id)
    done = manager.wait(job.id, TIMEOUT)
    assert done.state is JobState.SUCCEEDED
    assert done.error is None
    resumed = {
        e.stage.value
        for e in manager.events(job.id, follow=False)
        if e.type == "stage_progress" and e.message == "resumed from checkpoint"
    }
    assert {"transcribe", "segment"} <= resumed


def test_worker_crash_marks_job_failed(
    manager: JobManager, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_HANG", "transcribe")
    job = manager.submit(request(media))
    wait_for_event(
        manager, job, lambda e: e.type == "stage_progress" and e.stage.value == "transcribe"
    )
    manager._running[job.id].proc.kill()
    done = manager.wait(job.id, 20)
    assert done.state is JobState.FAILED
    assert done.error is not None
    assert "exited unexpectedly" in done.error.message
    assert done.error.retryable


def test_restart_marks_active_jobs_interrupted_and_they_resume(
    settings: Settings, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.ensure_dirs()
    store = SqliteJobStore(settings.db_path)
    ghost = Job(request=request(media), state=JobState.RUNNING)  # a server died mid-job
    store.create(ghost)
    mgr = JobManager(settings, store)
    try:
        assert mgr.start() == [ghost.id]
        assert mgr.get(ghost.id).state is JobState.INTERRUPTED
        mgr.resume(ghost.id)
        assert mgr.wait(ghost.id, TIMEOUT).state is JobState.SUCCEEDED
    finally:
        mgr.shutdown(grace_s=1.0)
        store.close()


def test_shutdown_interrupts_running_jobs(
    settings: Settings, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_HANG", "transcribe")
    settings.ensure_dirs()
    store = SqliteJobStore(settings.db_path)
    mgr = JobManager(settings, store)
    mgr.start()
    job = mgr.submit(request(media))
    wait_for_event(mgr, job, lambda e: e.type == "stage_progress" and e.stage.value == "transcribe")
    mgr.shutdown(grace_s=1.0)
    deadline = time.monotonic() + 10
    while True:
        current = store.get(job.id)
        assert current is not None
        if current.state is JobState.INTERRUPTED:
            break
        assert time.monotonic() < deadline
        time.sleep(0.1)
    store.close()


def test_concurrency_limit_queues_the_second_job(
    manager: JobManager, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_STEP_DELAY", "0.3")
    first = manager.submit(request(media))
    second = manager.submit(request(media))
    wait_for_event(
        manager, first, lambda e: e.type == "stage_progress" and e.stage.value == "transcribe"
    )
    assert manager.get(second.id).state is JobState.QUEUED
    assert manager.wait(first.id, TIMEOUT).state is JobState.SUCCEEDED
    assert manager.wait(second.id, TIMEOUT).state is JobState.SUCCEEDED


def test_cancel_queued_job_never_starts(
    manager: JobManager, media: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_STEP_DELAY", "0.3")
    first = manager.submit(request(media))
    second = manager.submit(request(media))
    wait_for_event(
        manager, first, lambda e: e.type == "stage_progress" and e.stage.value == "transcribe"
    )
    assert manager.cancel(second.id).state is JobState.CANCELLED
    manager.wait(first.id, TIMEOUT)
    time.sleep(0.5)
    assert manager.get(second.id).state is JobState.CANCELLED


def test_submit_validation(manager: JobManager, tmp_path: Path, media: Path) -> None:
    with pytest.raises(ScenshopError) as missing:
        manager.submit(request(tmp_path / "nope.wav"))
    assert missing.value.code == ErrorCode.MEDIA_NOT_FOUND
    by_id = DubRequest(media_id="m1", outputs=OutputSelection(subtitles=True))
    with pytest.raises(ScenshopError) as no_path:
        manager.submit(by_id)
    assert no_path.value.code == ErrorCode.INVALID_REQUEST


def test_unknown_job_and_delete_rules(manager: JobManager, media: Path) -> None:
    with pytest.raises(ScenshopError) as exc:
        manager.get(uuid4())
    assert exc.value.code == ErrorCode.JOB_NOT_FOUND
    job = manager.submit(request(media))
    manager.wait(job.id, TIMEOUT)
    with pytest.raises(ScenshopError):
        manager.resume(job.id)  # succeeded jobs do not resume
    assert manager.delete(job.id) is True
    assert not (manager.settings.jobs_dir / str(job.id)).exists()
