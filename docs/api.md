# Using the REST API

The API is what an app, a script or another service uses to run Scenshop. It does exactly what the CLI
does (same engine, same job store), so everything in the [guides](guides/subtitles.md) applies. The
contract is OpenAPI 3.1: the file `openapi.json` ships in every release, the running server serves it at
`/openapi.json` with interactive docs at `/docs`, and the [REST API reference](reference/api.md) lists
every operation.

```sh
scenshop serve                                   # http://127.0.0.1:8765
SCENSHOP_API__API_KEY=secret scenshop serve --host 0.0.0.0
```

## Security model

| Situation | Behaviour |
|---|---|
| Default | listens on `127.0.0.1` only; no key needed |
| Any other host | **refuses to start without an API key** |
| With a key | every `/v1` request except `GET /v1/health` must send `X-API-Key: <key>` (the interactive docs at `/docs` and `/openapi.json` are not protected); a wrong or missing key gets `401` |
| Browsers | list the origins in `api.cors_origins`; others are refused by the browser |
| Registering server files | off unless `api.allow_local_paths` is on, and limited to `api.local_path_roots` when set |

Put TLS in front (a reverse proxy) when you expose it beyond your machine. Keys are compared in constant
time and are never logged or returned. See the [security review](security-review.md).

## A job from start to finish

The examples use `curl`; `$KEY` is your API key and `$BASE` is `http://127.0.0.1:8765`.

**1. Upload**

```sh
curl -sH "X-API-Key: $KEY" -F file=@talk.mp4 $BASE/v1/media
```

```json
{"id": "9b1f0c6e2d4a4f0e8a77c3d5e1f20a11", "filename": "talk.mp4", "size_bytes": 18304112, "source": "upload", "created_at": "…"}
```

Uploads are streamed to disk and refused with `413 upload_too_large` as soon as they pass
`api.max_upload_mb`. To use a file already on the server, `POST /v1/media:register` with
`{"path": "/data/in/talk.mp4"}` (needs `allow_local_paths`); registered files are never deleted by
retention.

**2. Optional: look before you commit**

```sh
curl -sH "X-API-Key: $KEY" -X POST "$BASE/v1/media/$MEDIA/inspect?detect=true"
```

Returns streams, duration, codecs, and with `detect=true` the detected language with its confidence and
the alternatives. Use it to fill a language picker.

**3. Create the job**

```sh
curl -sH "X-API-Key: $KEY" -H 'content-type: application/json' $BASE/v1/jobs -d '{
  "media_id": "'$MEDIA'",
  "outputs": {"subtitles": true, "dub_audio": true},
  "target_lang": "es",
  "auto_confirm": false
}'
```

`202` with the job. Only `media_id` and `outputs` are required; every field is in the table below.

**4. Follow it**: `GET /v1/jobs/{id}/events`, a server-sent event stream described in
[Events](reference/events.md), or poll `GET /v1/jobs/{id}` for `state`, `stage` and `progress`.

**5. Confirm the language** if the job reaches `awaiting_confirmation`:

```sh
curl -sH "X-API-Key: $KEY" -H 'content-type: application/json' -X POST $BASE/v1/jobs/$ID/confirm -d '{}'
```

An empty body accepts the detected language; `{"source_lang": "es"}` overrides it.

**6. Download** each artifact from its `url` (kind, language, mime type and size are on the job). Artifact ids
are `dub-audio`, `dubbed-media`, `subtitles-<lang>-<format>` (for example `subtitles-es-srt`) and `report`:

```sh
curl -sH "X-API-Key: $KEY" -OJ $BASE/v1/jobs/$ID/artifacts/dub-audio
```

Range requests work, so a player can seek in the dub without downloading all of it.

## Job request fields

| Field | Default | Meaning |
|---|---|---|
| `media_id` | required | an uploaded or registered file |
| `outputs` | required | `{"subtitles": bool, "dub_audio": bool}`; at least one must be true |
| `target_lang` | `en` | language to translate into (see `GET /v1/languages`) |
| `source_lang` | detect | skip detection and the confirmation gate |
| `auto_confirm` | `false` | do not wait for confirmation; fails on a low-confidence detection |
| `subtitle_formats` | `["srt"]` | any of `srt`, `vtt` |
| `source_subtitles` | `false` | also write subtitles in the spoken language |
| `embed_subtitles` | `true` | video input: add the subtitles as a soft track |
| `keep_original_audio` | `true` | video input: keep the original track after the dub |
| `glossary` | `{}` | `{"term": "required translation"}` |
| `content_rating` | `general` | `general` or `adult`; see [content policy](concepts/content-and-privacy.md) |
| `profile` | server setting | `local`, `hybrid` or `cloud` |
| `providers` | `{}` | force `stt`, `diarization`, `separation`, `translation`, `tts`; `"none"` skips diarization or separation |
| `voice` | per speaker | one voice id for every speaker (see `GET /v1/voices`) |
| `clone_voice`, `consent_acknowledged` | `false` | [voice cloning](guides/voice-cloning.md); both are needed |
| `max_cost_usd` | none | fail if the estimate is higher (checked after language detection, before synthesis and translation) |

## The job object

```json
{
  "id": "3f9a…", "state": "running", "stage": "translate", "progress": 0.41,
  "request": { "…": "the fields above, as accepted" },
  "detection": {"language": "en", "confidence": 0.95, "alternatives": []},
  "cost": {"lines": []},
  "artifacts": [], "error": null,
  "created_at": "…", "updated_at": "…"
}
```

The cost estimate is delivered with the `awaiting_confirmation` event and written to the
[report](reference/report.md); the `cost` field on the job object is currently empty.

`error` is `{code, message, retryable, stage}` on a failed job; the codes are in
[Error codes](reference/errors.md). The request echoed back never contains uploaded content.

## All operations

| Area | Operations |
|---|---|
| Service | `GET /v1/health`, `GET /v1/system` (hardware, ffmpeg, providers, which keys are set), `GET /v1/languages`, `GET /v1/voices?lang=` |
| Media | `POST /v1/media`, `POST /v1/media:register`, `GET` and `DELETE /v1/media/{id}`, `POST /v1/media/{id}/inspect` |
| Jobs | `POST /v1/jobs`, `GET /v1/jobs?state=&limit=`, `GET` and `DELETE /v1/jobs/{id}` |
| Lifecycle | `GET /v1/jobs/{id}/events`, `POST …/confirm`, `…/cancel`, `…/resume` |
| Results | `GET /v1/jobs/{id}/artifacts/{artifact_id}` |
| Editing | `GET` and `PUT /v1/jobs/{id}/transcript`, `POST /v1/jobs/{id}/rerender`; see [Editing](guides/editing.md) |

`GET /v1/voices` lists the stock voices of the speech providers that are usable right now. A local
provider whose model files are not on disk is left out (it is never downloaded by a request), and a
paid provider is only listed when its key is set. `lang` narrows it to one language.

## Errors

Errors are `application/problem+json` with a stable `code`, for example `job_state_conflict` or
`upload_too_large`. They never echo your input and never contain server paths. Branch on the code and
the status, not the text. Validation errors (`422`) name the field and the rule that failed. The full
table with HTTP statuses is in [Error codes](reference/errors.md).

## A complete client in Python

```python
import httpx, json, time

BASE, KEY = "http://127.0.0.1:8765", "secret"
http = httpx.Client(base_url=BASE, headers={"X-API-Key": KEY}, timeout=60)

with open("talk.mp4", "rb") as f:
    media = http.post("/v1/media", files={"file": f}).raise_for_status().json()

job = (
    http.post(
        "/v1/jobs",
        json={
            "media_id": media["id"],
            "outputs": {"subtitles": True, "dub_audio": True},
            "target_lang": "es",
            "source_lang": "en",
        },
    )
    .raise_for_status()
    .json()
)

with httpx.stream(
    "GET", f"{BASE}/v1/jobs/{job['id']}/events", headers={"X-API-Key": KEY}, timeout=None
) as events:
    for line in events.iter_lines():
        if line.startswith("data:"):
            e = json.loads(line[5:])
            if e["type"] == "stage_progress":
                print(f"{e['overall']:.0%} {e['stage']}")
            elif e["type"] == "failed":
                raise SystemExit(e["error"]["code"])

job = http.get(f"/v1/jobs/{job['id']}").json()
for a in job["artifacts"]:
    with http.stream("GET", a["url"]) as r, open(a["filename"], "wb") as out:
        for chunk in r.iter_bytes():
            out.write(chunk)
```

## For app developers

- The schema uses stable `operationId`s (the Python function names), so generated clients have clean
  method names. A Dart client generated with `swagger_parser` from `openapi.json` is checked in CI.
- Additive changes (new fields, new endpoints, new enum values) can appear in a minor release, so
  clients should ignore unknown fields. Breaking changes need a new major version; see
  [Stability](stability.md).
- Progress through SSE works in browsers with `EventSource` (send the key through a same-origin proxy,
  because `EventSource` cannot set headers) and on mobile with any SSE client.
- Poll `GET /v1/jobs/{id}` at a low rate as a fallback if SSE is blocked by a proxy.

## Data lifetime

Finished jobs and unused uploads are deleted after `retention.days` (7 by default), so download results
promptly or raise the setting. See [Jobs](guides/jobs.md#deleting-and-retention).
