# Jobs: lifecycle, resume, cancel, clean up

Everything Scenshop does is a **job**. The CLI runs one job in the foreground; the API runs many in the
background. Both use the same job store, so the same commands and endpoints apply.

## States

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> probing
    probing --> awaiting_confirmation: language not given
    probing --> running: language given or --yes
    awaiting_confirmation --> running: confirm
    running --> succeeded
    running --> failed
    running --> cancelled
    running --> interrupted: server restarted
    failed --> queued: resume
    cancelled --> queued: resume
    interrupted --> queued: resume
```

| State | Meaning |
|---|---|
| `queued` | waiting for a worker slot (`jobs.max_concurrent_jobs`) |
| `probing` | reading the file and detecting the language |
| `awaiting_confirmation` | stopped at the language gate; waits for `confirm` |
| `running` | in the pipeline; `stage` and `progress` say where |
| `succeeded` | finished; the artifacts exist |
| `failed` | stopped with an [error code](../reference/errors.md) |
| `cancelled` | cancelled by you |
| `interrupted` | the server or machine stopped while it ran; it was marked on the next start |

`succeeded` is final. `failed`, `cancelled` and `interrupted` can be resumed.

## The language gate

After detection, a job **stops for you to confirm the language** (and the cost estimate), unless you
already named the language (`--from`, API `source_lang`) or asked it not to wait (`--yes`, API
`auto_confirm: true`). With `--yes`, a detection below 0.6 confidence **fails** with
`language_not_detected` instead of guessing; pass `--from` to choose the language yourself.

```sh
curl -X POST -H "X-API-Key: $KEY" -H 'content-type: application/json' \
  -d '{"source_lang": "es"}' localhost:8765/v1/jobs/$ID/confirm
```

## Resuming

Each finished stage writes a checkpoint, so a resumed job picks up after the last good stage and
reuses everything before it. Expensive work (recognition, separation, translation) is not paid twice.

```sh
scenshop jobs resume 3f9a            # prefix of the job id is enough
```

```http
POST /v1/jobs/{id}/resume
```

The report lists the stages that were reused in `resumed_stages`. Resume only works while the job's
work files exist, so a purged job cannot be resumed.

## Cancelling

- **CLI foreground job:** press Ctrl-C. The worker is asked to stop at the next safe point and then
  ended after a short grace period; the job becomes `cancelled`.
- **A queued or interrupted job:** `scenshop jobs cancel <id>`. A job that is running in another process
  has to be cancelled there (Ctrl-C), or through the API if the server runs it.
- **API:** `POST /v1/jobs/{id}/cancel` returns `202`. The job reaches `cancelled` within a few seconds,
  and nothing keeps running in the background.

Cloned voices are deleted from the provider on a normal finish, on failure and on a cooperative cancel.
If a worker is killed hard (a crash, or a server stop that outlasts the cancel grace period) the cleanup
cannot run: the audit log then shows a `voice_created` without a `voice_deleted`, and you can delete
the voice at the provider by hand.

## Looking at jobs

```sh
scenshop jobs ls --state failed --limit 5
scenshop jobs show 3f9a              # state, stage, detection, error, artifacts
scenshop jobs show 3f9a --json
```

```http
GET /v1/jobs?state=running&limit=50
GET /v1/jobs/{id}
```

## Deleting and retention

Finished jobs and uploads nobody uses are removed after `retention.days` (7 by default). The API server
applies this when it starts and every hour, and the CLI before each `dub`. Remove them by hand when you like:

```sh
scenshop jobs purge --dry-run            # what retention would remove now
scenshop jobs purge --older-than 2d
scenshop jobs purge --all --yes          # everything finished, no questions
```

```http
DELETE /v1/jobs/{id}                      # one finished job, its files and its events
```

`DELETE` on a job that is still running returns `409 job_state_conflict`: cancel it first.

Purging removes the job's files, transcripts and outputs, and uploads that no job refers to. It never
deletes the cloning audit log. Set `SCENSHOP_RETENTION__DAYS` to a larger number to keep results longer.
`retention.delete_media_on_success` removes the uploaded file of a succeeded job at the next sweep
(hourly when serving, or at the next `scenshop dub`), which is useful for sensitive material; the job
cannot be re-rendered afterwards.

## Concurrency

`jobs.max_concurrent_jobs` (default 1) jobs run at once; more wait as `queued`. Each job runs in its own
worker process, so a crash or an out-of-memory in one job cannot take the server down, and memory is
returned to the system when the job ends. Raise the number only if the machine has the memory and GPU
memory for it.
