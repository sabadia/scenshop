# Error codes

Every failure Scenshop expects has a stable **code**. The CLI prints it, jobs store it in `error.code`,
and the REST API returns it in an `application/problem+json` body. Branch on the code, never on the
human text, which can change.

```json
{
  "type": "about:blank",
  "title": "Job state conflict",
  "status": 409,
  "code": "job_state_conflict",
  "detail": "job is running, not awaiting confirmation",
  "retryable": false
}
```

Validation failures (`422`) also carry `errors`, a list of `{loc, msg, type}` entries that say **which
field** is wrong but never echo the value you sent. Error bodies never contain server file paths.

| Code | HTTP | Meaning | What to do |
|---|---|---|---|
| `invalid_request` | 422 | a field is missing or invalid, or the options contradict each other (for example source and target are the same, or no output was requested) | fix the request; `errors` names the field |
| `media_not_found` | 404 | the `media_id` or the file path does not exist | upload again, or check the path |
| `media_unsupported` | 415 | ffprobe cannot read the file | convert it, or check it is a media file |
| `upload_too_large` | 413 | the upload is over `api.max_upload_mb` | raise the limit, or send a smaller file |
| `unauthorized` | 401 | the `X-API-Key` header is missing or wrong | send the key |
| `forbidden` | 403 | the request is not allowed, for example registering a local path when that is switched off | change the setting or the request |
| `no_audio_stream` | 422 | the file has no audio to work with | use a file with audio |
| `tool_missing` | 503 | ffmpeg or ffprobe is not installed | install ffmpeg; `scenshop doctor` shows what was found |
| `tool_failed` | 502 | ffmpeg or another tool exited with an error | run with `scenshop -vv ...`, check the file; attach `doctor --bundle` to a bug report |
| `language_not_detected` | 422 | detection was not confident enough (below 0.6) with `--yes`, or no speech was found | pass `--from` / `source_lang` |
| `provider_unavailable` | 503 | no allowed provider can do a required stage, or a forced one is not installed or keyed | the message says what to install or set |
| `provider_failed` | 502 | a provider call failed (network, quota, bad response, missing gated model) | check the message, retry (`retryable` says whether it may succeed) |
| `content_refused` | 422 | every permitted provider refused the content | use a local translator, or permit a reviewed cloud provider for adult jobs |
| `cloning_not_allowed` | 403 | the cloning provider refused: your plan does not include it, or it rejected the sample. (Missing consent or an adult job is refused earlier, as `invalid_request` or a CLI usage error) | see [Voice cloning](../guides/voice-cloning.md) |
| `cost_limit_exceeded` | 402 | the estimate is above `--max-cost` / `max_cost_usd` | raise the limit or choose cheaper providers |
| `job_not_found` | 404 | no job with that id | check the id |
| `artifact_not_found` | 404 | the job has no such artifact (yet) | list the job's artifacts |
| `job_state_conflict` | 409 | the action does not fit the job's state, for example confirming a running job or editing one that is still running | wait, or check `state` |
| `cancelled` | 409 | the job was cancelled | resume it if you want it back |
| `internal` | 500 | an unexpected error | report it with `doctor --bundle`; the message is deliberately generic |

`retryable` is `true` for failures that can succeed on a second try, such as a rate limit or a network
error, and `false` for ones that need a change first.

On the CLI a failure prints `error (<code>): <message>` to standard error and exits with a status that
says what kind of failure it was:

| Exit | Meaning |
|---|---|
| 0 | success |
| 2 | usage, not found or state problem: `invalid_request`, `media_not_found`, `media_unsupported`, `no_audio_stream`, `job_not_found`, `job_state_conflict` |
| 3 | `provider_unavailable` |
| 4 | `tool_missing` |
| 5 | `cloning_not_allowed` |
| 6 | `content_refused` |
| 7 | `cost_limit_exceeded` |
| 130 | `cancelled` |
| 1 | any other failure |
