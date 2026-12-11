"""Retention: what gets removed, what never does."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scenshop.config.settings import RetentionSettings, Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import DubRequest, Job, JobState, OutputSelection
from scenshop.services.job_manager import JobManager
from scenshop.services.media_registry import MediaRegistry
from scenshop.services.retention import parse_age, purge, sweep_expired
from scenshop.services.stores.sqlite import SqliteJobStore

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


@pytest.fixture
def world(settings: Settings) -> Iterator[tuple[JobManager, MediaRegistry, SqliteJobStore]]:
    settings.ensure_dirs()
    store = SqliteJobStore(settings.db_path)
    yield JobManager(settings, store), MediaRegistry(settings), store
    store.close()


def upload(registry: MediaRegistry, name: str = "clip.wav", size: int = 100) -> Path:
    session = registry.begin_upload(name)
    session.write(b"\x01" * size)
    return session.commit().path


def make_job(world, media: Path, state: JobState, age: timedelta, *, files: int = 2) -> Job:  # type: ignore[no-untyped-def]
    manager, _, store = world
    job = Job(
        request=DubRequest(input_path=media, outputs=OutputSelection(subtitles=True)),
        state=state,
        created_at=NOW - age,
        updated_at=NOW - age,  # create() keeps it; update() would stamp the current time
    )
    store.create(job)
    folder = manager.settings.jobs_dir / str(job.id) / "out"
    folder.mkdir(parents=True)
    for i in range(files):
        (folder / f"f{i}.txt").write_bytes(b"x" * 10)
    return job


def exists(world, job: Job) -> bool:  # type: ignore[no-untyped-def]
    manager, _, store = world
    return store.get(job.id) is not None or (manager.settings.jobs_dir / str(job.id)).exists()


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("30m", timedelta(minutes=30)),
        ("12h", timedelta(hours=12)),
        ("7d", timedelta(days=7)),
        ("2w", timedelta(weeks=2)),
    ],
)
def test_parse_age(text: str, expected: timedelta) -> None:
    assert parse_age(text) == expected


@pytest.mark.parametrize("bad", ["", "7", "d", "-1d", "7 days", "1.5d"])
def test_parse_age_rejects_nonsense(bad: str) -> None:
    with pytest.raises(ScenshopError) as exc:
        parse_age(bad)
    assert exc.value.code is ErrorCode.INVALID_REQUEST


def test_old_finished_jobs_go_and_recent_or_active_ones_stay(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    media = upload(registry)
    old_done = make_job(world, media, JobState.SUCCEEDED, timedelta(days=10))
    old_failed = make_job(world, media, JobState.FAILED, timedelta(days=9))
    recent = make_job(world, media, JobState.SUCCEEDED, timedelta(days=1))
    old_running = make_job(world, media, JobState.RUNNING, timedelta(days=30))
    old_queued = make_job(world, media, JobState.QUEUED, timedelta(days=30))

    report = purge(manager, registry, older_than=timedelta(days=7), now=NOW)

    assert report.jobs == 2
    assert report.bytes_freed == 40
    assert not exists(world, old_done)
    assert not exists(world, old_failed)
    for kept in (recent, old_running, old_queued):
        assert exists(world, kept)
    assert media.is_file()  # other jobs still use the upload


def test_dry_run_changes_nothing(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    job = make_job(world, upload(registry), JobState.SUCCEEDED, timedelta(days=30))
    report = purge(manager, registry, older_than=timedelta(days=1), dry_run=True, now=NOW)
    assert (report.jobs, report.dry_run) == (1, True)
    assert exists(world, job)


def test_uploads_go_when_no_job_refers_to_them_and_they_are_old_enough(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    orphan = upload(registry, "orphan.wav")
    used = upload(registry, "used.wav")
    future = NOW + timedelta(days=30)  # the uploads are "old" relative to this clock
    make_job(world, used, JobState.SUCCEEDED, timedelta(days=-29))  # a day old at that time
    report = purge(manager, registry, older_than=timedelta(days=7), now=future)
    assert report.media == 1
    assert not orphan.exists()
    assert used.exists()  # a remaining job (it can still be re-rendered) needs it
    fresh = upload(registry, "fresh.wav")
    purge(manager, registry, older_than=timedelta(days=7), now=datetime.now(UTC))
    assert fresh.exists()  # too young


def test_the_media_of_an_active_job_is_never_removed(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    media = upload(registry)
    make_job(world, media, JobState.RUNNING, timedelta(minutes=1))
    purge(manager, registry, older_than=None, now=NOW)
    assert media.exists()


def test_all_removes_every_finished_job_and_unused_upload(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    media = upload(registry)
    job = make_job(world, media, JobState.SUCCEEDED, timedelta(seconds=5))
    report = purge(manager, registry, older_than=None, now=NOW)
    assert not exists(world, job)
    assert (report.jobs, report.media) == (1, 1)
    assert not media.exists()


def test_registered_originals_are_never_deleted(world, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    manager.settings.api = manager.settings.api.model_copy(update={"allow_local_paths": True})
    original = tmp_path / "my-video.wav"
    original.write_bytes(b"1")
    record = MediaRegistry(manager.settings).register_path(str(original))
    purge(manager, registry, older_than=None, now=NOW)
    assert original.exists()  # the user's own file
    with pytest.raises(ScenshopError):
        registry.get(record.id)  # but the registry entry is gone


def test_delete_media_on_success_is_opt_in(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    media = upload(registry)
    make_job(world, media, JobState.SUCCEEDED, timedelta(days=1))
    purge(manager, registry, older_than=timedelta(days=7), now=NOW)
    assert media.exists()
    manager.settings.retention = RetentionSettings(days=7, delete_media_on_success=True)
    purge(manager, registry, older_than=timedelta(days=7), now=NOW)
    assert not media.exists()
    still_failed = upload(registry, "b.wav")
    make_job(world, still_failed, JobState.FAILED, timedelta(days=1))
    purge(manager, registry, older_than=timedelta(days=7), now=NOW)
    assert still_failed.exists()  # a failed job may be resumed


def test_the_automatic_sweep_follows_the_retention_setting(world) -> None:  # type: ignore[no-untyped-def]
    manager, registry, _ = world
    media = upload(registry)
    job = make_job(world, media, JobState.SUCCEEDED, timedelta(days=400))
    manager.settings.retention = RetentionSettings(days=None)
    assert sweep_expired(manager, registry).nothing
    assert exists(world, job)
    manager.settings.retention = RetentionSettings(days=7)
    assert sweep_expired(manager, registry).jobs == 1
