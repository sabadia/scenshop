# Content, privacy and safety

Scenshop processes other people's media, some of it explicit and all of it personal. These are the
rules it follows and the knobs you have. The reasoning is in
[ADR 0005](../adr/0005-logging-and-privacy.md), [ADR 0006](../adr/0006-adult-content-and-cloning-policy.md),
[ADR 0007](../adr/0007-translation-providers-and-content-policy.md) and
[ADR 0009](../adr/0009-voice-cloning.md).

!!! warning "Acceptable use"
    Use Scenshop only with media you have the right to process, and only with **lawful content
    involving consenting adults**. Do not use it with material depicting minors or non-consensual
    acts. Test fixtures in this repository are synthetic and contain no explicit media.

## Content rating

Every job has a `content_rating`: `general` (default) or `adult`. Set it with `--adult` on the CLI,
`"content_rating": "adult"` in the API, or change the default with `SCENSHOP_CONTENT__DEFAULT_RATING`.

An **adult** job changes routing, not behaviour:

- Providers are used only if they are marked as permitting explicit content in the provider registry
  (the local ones: Whisper family, pyannote, audio-separator, Ollama, MADLAD-400, Kokoro,
  Rubber Band), or you named them in `SCENSHOP_CONTENT__ADULT_ALLOWED_CLOUD_PROVIDERS`. Cloud
  providers default to **not** permitted because many vendors restrict sexually explicit material.
- Only add a cloud provider to that list after reading its usage policy.
- Voice cloning is refused outright, up front: a usage error on the CLI, a `422 invalid_request` over the API.

If you did not label a job and a cloud provider refuses a line, the refusal is treated as a signal: the
rest of the job is restricted to providers cleared for explicit content and you are told. Refusal
detection recognises safety stops, empty or moralising output and error responses.

## Refusals are never silent

When a translator refuses or fails to translate a line:

1. only the affected lines are retried on the next permitted provider,
2. if no permitted provider accepts a line, the line is **kept in the original audio** and flagged in
   the report (`refused_unit_ids`),
3. nothing is dropped, summarised, softened or "sanitised" along the way.

An edited line (see [Editing and re-rendering](../guides/editing.md)) that a provider had refused
becomes dubbable once you supply the text yourself.

## Non-speech sounds

Whisper models invent text on moans, breathing and music. Recognition therefore uses voice-activity
gating and hallucination filters (no-speech probability, compression ratio, log-probability and
repetition checks), and language detection only looks at windows that contain speech. The mixer keeps
the original vocal stem outside dubbed lines, so laughs, breaths and other non-verbal sounds survive.
The report's `transcript_filter` shows how many segments were kept and dropped.

## What never leaves your machine through telemetry

Logs, traces, metrics, error messages, the job report and the REST API's error bodies carry
**metadata only**: ids, durations, counts, stage and provider names, costs and error codes. They never
carry:

- transcript or translation text,
- audio or video frames,
- request bodies, headers or query strings,
- exception messages (exceptions are recorded as `SanitizedError: <Type> code=<code> stage=<stage>`),
- the content rating (telemetry never carries it; the job report does, because it stays on your machine).

Several layers back this up: the Logfire logging bridge strips exception text, the API's request span
reads only the method, the route template and the status, FastAPI's own telemetry is switched off, and
tests plant a sentinel string in a request and in an exception and assert it appears nowhere in the
exported telemetry.

Provider calls necessarily send content to the provider you chose: cloud speech recognition receives
audio, cloud translation receives text, cloud voices receive text. Use `--profile local` to avoid that
entirely.

## Voice cloning

Cloning gives each speaker a synthetic voice built from their own speech. It is **off by default** and
needs all of the following:

- `--clone-voice` and `--i-have-consent` (API: `clone_voice` and `consent_acknowledged`), confirming
  that every speaker agreed,
- a job that is not adult-rated,
- a provider that supports it: ElevenLabs instant voice cloning, on a plan that includes it (local
  cloning is not available yet).

How it is handled:

- the reference is cut from clean solo speech of each speaker; speakers without enough keep a stock voice
  (counted as `short_references` in the report),
- cloned voices are **deleted from the provider when the job ends**, including on failure,
- `<data dir>/audit/cloning-audit.jsonl` records `consent_recorded`, `voice_created` and `voice_deleted`
  events with job and voice ids, never audio or text,
- a re-render of a cloned job clones again rather than keeping voices around.

If your ElevenLabs plan does not include instant cloning the job fails with `cloning_not_allowed` (HTTP 403)
and a message that says so.

## Data on disk and retention

Everything lives under the data directory: uploads, per-job working files and outputs, models, logs and
the job database. New folders are created owner-only (`0700`).

- Finished jobs and the uploads nothing refers to are deleted after `retention.days` (default **7**;
  `SCENSHOP_RETENTION__DAYS`; use a large number to keep results longer). The API server checks hourly
  and `scenshop dub` checks when it starts.
- `retention.delete_media_on_success` removes the uploaded file of a job that succeeded at the next
  retention sweep (hourly when serving, or at the next `scenshop dub`). You cannot re-render afterwards.
- `scenshop jobs purge [--older-than 7d | --all] [--dry-run] [--yes]` does it on demand.
- Files you registered from your own disk (`media:register`) are never deleted, and the cloning audit
  log is always kept.
- The API streams uploads to disk with a size limit (`api.max_upload_mb`) and never reads them into
  memory, and artifact downloads only serve files that belong to the job.

## API security

- Loopback bind by default; any other bind **requires** `SCENSHOP_API__API_KEY` and the server refuses
  to start without it. Clients send it as `X-API-Key`; compare is constant time.
- `media:register` (referencing server-side files) is off unless `api.allow_local_paths` is set, and is
  then confined to `api.local_path_roots`.
- CORS is closed unless you list origins in `api.cors_origins`.
- Error bodies are RFC 9457 problem documents with a stable `code`, never echo your input and never
  include server file paths.
- API keys are held as secrets, scrubbed from logs, and `doctor` only reports whether they are set.

The [security review](../security-review.md) lists what was checked and what remains.
