# Events

Both the CLI progress display and the REST `events` endpoint are driven by the same stream of events.
Each event has a `type`, the `job_id`, a monotonically increasing `seq` and a timestamp `ts`.

## The event types

| `type` | When | Extra fields |
|---|---|---|
| `state_changed` | the job moved to a new state | `state` |
| `stage_progress` | progress inside a stage | `stage`, `stage_index`, `stage_count`, `progress` (0 to 1 within the stage), `overall` (0 to 1 for the job), `message`, `eta_s` |
| `awaiting_confirmation` | the language needs confirming | `detection` (language, confidence, alternatives), `cost_estimate` |
| `artifact_ready` | an output file exists | `artifact` (id, kind, filename, language, mime_type, size_bytes, `url`) |
| `failed` | the job failed | `error` (`code`, `message`, `retryable`, `stage`) |

Artifact kinds are `dubbed_media`, `dub_audio`, `subtitles`, `transcript` and `report`.

## Over HTTP: server-sent events

```http
GET /v1/jobs/{id}/events
Accept: text/event-stream
X-API-Key: ...
```

Each message uses the event type as the SSE `event`, the `seq` as the SSE `id`, and a JSON `data`:

```text
retry: 3000
id: 7
event: stage_progress
data: {"type":"stage_progress","job_id":"…","seq":7,"ts":"2026-12-11T12:15:58Z","stage":"translate","stage_index":7,"stage_count":11,"progress":0.5,"overall":0.41,"message":null,"eta_s":12.0}

: keep-alive
```

Behaviour you can rely on:

- **Replay.** The server first sends every stored event after the one you name, then follows live. Send
  `Last-Event-ID: <seq>` (browsers do this automatically on reconnect) or the query `?after=<seq>`.
- **Ordering.** `seq` increases by one per event for a job; no event is skipped or duplicated.
- **Keep-alive.** A comment line `: keep-alive` is sent every 15 seconds of silence, so proxies do not close
  an idle stream.
- **End of stream.** The stream closes after the job reaches `succeeded`, `failed`, `cancelled` or
  `interrupted`, once all events have been sent. Open it again after a resume.
- **Retry.** The first message carries `retry: 3000`, the reconnect delay in milliseconds.
- **No content.** Events carry stage names, numbers and artifact descriptors. They never include text
  from the media. Artifact `url`s are relative to the server.

## A client sketch

```python
import httpx, json

with httpx.stream("GET", f"{base}/v1/jobs/{job_id}/events",
                  headers={"X-API-Key": key}, timeout=None) as r:
    event = None
    for line in r.iter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data = json.loads(line[5:])
            print(event, data.get("overall"), data.get("stage"))
```

For the language gate, wait for `awaiting_confirmation`, show `detection` and `cost_estimate` to the
user, then `POST /v1/jobs/{id}/confirm` with `{"source_lang": "es"}` to override or `{}` to accept.
