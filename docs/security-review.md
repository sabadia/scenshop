# Security review (M9, before 1.0)

Scope: the REST API, the CLI, the job runner, media handling and secret/privacy handling. This was
a code review done by the maintainers' assistant plus automated checks, not an independent
penetration test. Every finding below has a regression test.

## Findings and fixes

| # | Finding | Fix |
|---|---------|-----|
| 1 | The upload size limit was enforced after Starlette had already spooled the whole body to disk, so a client could fill the disk with an oversized or endless (chunked) upload. | `BodyLimitMiddleware` checks `Content-Length` and counts the bytes that actually arrive, answering 413 and stopping the read. Uploads get `max_upload_mb` plus 1 MiB of framing; every other body is limited to 16 MiB. |
| 2 | Tool errors (ffmpeg, file lookups) can quote server file paths, and job errors were returned to API clients verbatim. | Paths are replaced with `<path>` in job views and in the SSE `failed` event. |
| 3 | Uploaded media, transcripts and the cloning audit log lived in folders created with the default umask (often readable by other local users). | New data folders are created owner-only (`0700`). Existing folders are never changed, because the user may have pointed us at them. |
| 4 | Any authenticated client could register any readable server file when `allow_local_paths` was on. | New `api.local_path_roots` confines registered files to chosen folders (symlinks and `..` are resolved first). Without it, behaviour is as before and documented. |
| 5 | ffmpeg and ffprobe read user media with every protocol enabled. A playlist or descriptor inside a malicious file could make them request network URLs. | Inputs we did not create use `-protocol_whitelist file`. The ffmpeg 8 used in development already refuses such playlists, so this is defence in depth and is verified by an argument-level test; the behavioural test skips when the build is already safe. |

## Checked and found sound

- **Path traversal:** media ids are 32 hex characters and validated before any path is built; upload
  file names pass through `safe_filename` (no directories, no exotic characters, length-capped);
  artifact downloads resolve the path and require it to stay inside the job directory.
- **API key:** compared in constant time; absent key means loopback only, and the server refuses to
  bind another interface without one. The key is a `SecretStr`, never serialised, and the CLI flag is
  discouraged in favour of the environment variable.
- **No server paths in API models:** requests and artifacts are exposed through views that omit
  `input_path`; this is asserted by tests.
- **Subprocesses:** every call uses an argument list, never a shell. User-influenced strings that
  reach ffmpeg arguments are language codes validated against ISO 639.
- **Secrets:** providers read keys from settings only, send them in headers, never in URLs or error
  messages; log scrubbing patterns cover common key shapes; `scenshop doctor` prints only whether a
  key is set.
- **Content in logs:** error messages carry types and ids, never transcript text; reports hold counts
  and timings (asserted by tests, ADR 0005).
- **Dependencies:** `pip-audit` on the exported lock file found no known vulnerabilities on the
  review date. Dependabot and dependency review run on every pull request.
- **Cloning:** consent is enforced at four layers and cloned voices are deleted after each job (ADR 0009).

## Not covered, accepted risks and follow-ups

- No independent penetration test, fuzzing of ffmpeg, or review of third-party model code (model
  weights are downloaded from Hugging Face and GitHub releases; the Kokoro files are pinned by
  SHA-256, others are not).
- A crafted media file is parsed by ffmpeg, whose own vulnerabilities are outside our control: keep
  ffmpeg current (the Docker images use the distribution's patched build) and run the server as a
  non-root user, as the images do.
- ffmpeg can still follow *local* paths inside a playlist; a deployment exposed to untrusted users
  should also confine the process with the operating system (container, read-only mounts).
- Registered local files are read where they are. Use `local_path_roots` on shared hosts.
- There is no per-client rate limiting, quota or multi-user isolation: one API key means one
  trusted party. Put the API behind a reverse proxy for anything more.
- Hard-killing a worker during a cloned-voice job can leave the temporary voice on the provider
  account; the audit log shows the id (ADR 0009).
