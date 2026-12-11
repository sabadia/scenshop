# Using the REST API

```sh
scenshop serve                       # http://127.0.0.1:8765, interactive docs at /docs
SCENSHOP_API__API_KEY=secret scenshop serve --host 0.0.0.0
```

The server listens on loopback by default and refuses to listen on any other interface without an
API key, sent as the `X-API-Key` header. The complete list of operations is in the
[REST API reference](reference/api.md), and the contract is `openapi.json`.

## A job from start to finish

1. **Upload.** `POST /v1/media` (multipart) returns a `media_id`. Uploads above `max_upload_mb` are
   refused with 413 before they are stored.
2. **Create the job.** `POST /v1/jobs` with
   `{"media_id": "...", "outputs": {"subtitles": true, "dub_audio": true}, "target_lang": "es"}`
   returns `202` and the job.
3. **Follow it.** `GET /v1/jobs/{id}/events` is a server-sent event stream. Reconnect with the
   `Last-Event-ID` header to replay what you missed. If the language needs confirming the job waits
   in `awaiting_confirmation`; answer with `POST /v1/jobs/{id}/confirm`.
4. **Download.** Each artifact has a `url`; Range requests are supported.

Other operations: `POST /v1/jobs/{id}/cancel`, `POST /v1/jobs/{id}/resume`,
`GET` and `PUT /v1/jobs/{id}/transcript` with `POST /v1/jobs/{id}/rerender` to edit translated lines
and render again, and `DELETE /v1/jobs/{id}`.

## Errors

Errors are `application/problem+json` with a stable `code` such as `job_state_conflict` or
`upload_too_large`. They never echo your input back and never contain server file paths. Branch on
`code` (and the status), not on the human text.

## Data lifetime

Finished jobs and unused uploads are deleted after `retention.days` (7 by default), so download
results promptly or raise the setting.
