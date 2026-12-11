# 0003 — In-process JobManager over SQLite

**Status:** Accepted (2026-12-11)

## Context
Jobs run for minutes, must be cancellable (including running ffmpeg/torch work), survive restarts, and stream progress. The server runs both beside a desktop app and on a GPU box.

## Decision
Write a small `JobManager`: SQLite stores jobs and events (monotonic `seq`); each job runs in a spawned subprocess; a semaphore limits concurrent GPU jobs; events flow worker → `multiprocessing.Queue` → persisted → asyncio fan-out to SSE subscribers; cancel is cooperative first, then terminate/kill. On start, `running` jobs become `interrupted` and can resume from stage checkpoints. A `JobStore` port allows Postgres later.

## Consequences
- No broker to install for desktop use. Celery is too heavy; Huey cannot cancel a running task; arq/SAQ need Redis.
- Multi-node scaling later means a Postgres store plus Procrastinate behind the same port.
