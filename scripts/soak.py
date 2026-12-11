"""Soak test: many concurrent jobs, cancels and deletes through the real job manager.

    uv run python scripts/soak.py --duration 300 --concurrency 4          # a few minutes (CI)
    uv run python scripts/soak.py --duration 86400 --concurrency 4        # the 24 h release soak

Uses the deterministic fake providers, so it measures the job system (spawned workers, event
store, cancellation, cleanup), not the models. It fails when, after everything has settled,
worker processes, threads or file descriptors have not returned to their baseline, when the
parent's memory keeps growing, when a job ends in an unexpected state, or when files are left
behind after jobs were deleted. Progress is printed as one JSON line per interval.
"""

import argparse
import json
import os
import random
import sys
import tempfile
import threading
import time
from multiprocessing import active_children
from pathlib import Path

from scenshop.adapters.fakes.wav import write_silence
from scenshop.config.settings import Settings
from scenshop.domain.jobs import DubRequest, JobState, OutputSelection
from scenshop.services.job_manager import JobManager
from scenshop.services.stores.sqlite import SqliteJobStore

FINAL = {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}
MEMORY_GROWTH_LIMIT_MB = 60.0
FD_SLACK = 8
THREAD_SLACK = 2


def open_fds() -> int:
    for folder in ("/proc/self/fd", "/dev/fd"):
        try:
            return len(list(Path(folder).iterdir()))
        except OSError:
            continue
    return -1  # unsupported platform (Windows): the check is skipped


def rss_mb() -> float:
    try:
        import resource
    except ImportError:  # Windows: no cheap peak-memory reading, so the memory check is skipped
        return 0.0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


def snapshot(label: str, **extra: object) -> dict[str, object]:
    return {
        "t": round(time.monotonic() - START, 1),
        "label": label,
        "workers": len(active_children()),
        "threads": threading.active_count(),
        "fds": open_fds(),
        "peak_rss_mb": round(rss_mb(), 1),
        **extra,
    }


def submit_batch(
    manager: JobManager, media: Path, size: int, cancel_ratio: float, rng: random.Random
):
    jobs = []
    for _ in range(size):
        dub = rng.random() < 0.5
        outputs = OutputSelection(dub_audio=dub, subtitles=True)
        jobs.append(
            manager.submit(DubRequest(input_path=media, outputs=outputs, auto_confirm=True))
        )
    cancelled = {j.id for j in jobs if rng.random() < cancel_ratio}
    return jobs, cancelled


def run_round(manager: JobManager, media: Path, size: int, cancel_ratio: float, rng: random.Random):
    jobs, cancel = submit_batch(manager, media, size, cancel_ratio, rng)
    time.sleep(rng.uniform(0.05, 0.6))  # let some of them get going
    for job_id in cancel:
        manager.cancel(job_id)
    problems: list[str] = []
    for job in jobs:
        final = manager.wait(job.id, timeout=180)
        if final.state not in FINAL:
            problems.append(f"job ended as {final.state.value}")
        elif final.state is JobState.FAILED and job.id not in cancel:
            problems.append("job failed unexpectedly")
        manager.delete(job.id)
    return len(jobs), len(cancel), problems


def main() -> int:
    global START
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--duration", type=float, default=120.0, help="seconds to keep going")
    parser.add_argument("--concurrency", type=int, default=3, help="jobs running at once")
    parser.add_argument(
        "--batch", type=int, default=0, help="jobs per round (default 2x concurrency)"
    )
    parser.add_argument("--cancel-ratio", type=float, default=0.3)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    os.environ["SCENSHOP_FAKE_PROVIDERS"] = "true"  # inherited by the spawned workers
    os.environ["SCENSHOP_FAKE_STEP_DELAY"] = "0.02"
    START = time.monotonic()
    rng = random.Random(args.seed)  # noqa: S311 - test traffic, not security
    batch = args.batch or args.concurrency * 2
    problems: list[str] = []

    with tempfile.TemporaryDirectory(prefix="scenshop-soak-") as tmp:
        root = Path(tmp)
        settings = Settings(data_dir=root / "data")
        settings.ensure_dirs()
        settings.jobs = settings.jobs.model_copy(update={"max_concurrent_jobs": args.concurrency})
        media = write_silence(root / "clip.wav", 8.0)
        store = SqliteJobStore(settings.db_path)
        manager = JobManager(settings, store, cancel_grace_s=1.0)
        manager.start()

        # warm up once, then take the baseline the final state is compared with
        run_round(manager, media, batch, 0.0, rng)
        time.sleep(1.0)
        baseline = snapshot("baseline")
        print(json.dumps(baseline), flush=True)

        deadline = time.monotonic() + args.duration
        total = cancelled = rounds = 0
        next_report = time.monotonic() + 30
        while time.monotonic() < deadline:
            n, c, found = run_round(manager, media, batch, args.cancel_ratio, rng)
            total, cancelled, rounds = total + n, cancelled + c, rounds + 1
            problems += found
            if time.monotonic() >= next_report:
                print(json.dumps(snapshot("progress", rounds=rounds, jobs=total)), flush=True)
                next_report += 30

        time.sleep(2.0)  # let supervisors exit
        final = snapshot("final", rounds=rounds, jobs=total, cancelled=cancelled)
        print(json.dumps(final), flush=True)

        if final["workers"] != 0:
            problems.append(f"{final['workers']} worker process(es) still alive")
        if baseline["fds"] != -1 and int(final["fds"]) > int(baseline["fds"]) + FD_SLACK:  # type: ignore[arg-type]
            problems.append(f"file descriptors grew from {baseline['fds']} to {final['fds']}")
        if int(final["threads"]) > int(baseline["threads"]) + THREAD_SLACK:  # type: ignore[arg-type]
            problems.append(f"threads grew from {baseline['threads']} to {final['threads']}")
        growth = float(final["peak_rss_mb"]) - float(baseline["peak_rss_mb"])  # type: ignore[arg-type]
        if growth > MEMORY_GROWTH_LIMIT_MB:
            problems.append(f"peak memory grew by {growth:.0f} MB")
        leftovers = list(settings.jobs_dir.iterdir())
        if leftovers:
            problems.append(f"{len(leftovers)} job folder(s) left after deleting every job")
        if store.list_jobs(limit=10):
            problems.append("job rows left after deleting every job")
        manager.shutdown(grace_s=1.0)
        store.close()

    print(json.dumps({"ok": not problems, "problems": sorted(set(problems))}), flush=True)
    return 1 if problems else 0


START = time.monotonic()

if __name__ == "__main__":
    sys.exit(main())
