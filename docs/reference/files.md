# Files and data directory

Everything Scenshop stores lives under one **data directory**. Find it with `scenshop doctor` or
`GET /v1/system`; change it with `SCENSHOP_DATA_DIR`. New folders are created owner-only (`0700`);
existing folders keep whatever permissions you gave them.

Default locations (from `platformdirs`): `~/Library/Application Support/scenshop` on macOS,
`~/.local/share/scenshop` on Linux, `%LOCALAPPDATA%\scenshop\scenshop` on Windows, and `/data` in the Docker
images.

```text
<data dir>/
  scenshop.db                       job and event database (SQLite)
  media/                            uploaded files, one folder per media id
  models/                           downloaded model files
    kokoro/                         kokoro-v1.0.onnx, voices-v1.0.bin
    ...                             faster-whisper, audio-separator and Hugging Face caches
  jobs/<job id>/
    out/                            the outputs and the report (what artifacts point at)
    work/                           checkpoints and intermediate files
      <stage>.checkpoint.json       one per finished stage: what resume and re-render reuse
      clips/ mix/ references/       synthesized clips, mix buses, cloning reference audio
  logs/
    scenshop-api.log                rotating JSON logs, one file per interface
    scenshop-cli.log
    scenshop-worker.log
  audit/
    cloning-audit.jsonl             consent and voice lifecycle records (kept across purges)
  tmp/                              scratch space (for example Groq audio chunks)
```

## What is sensitive

| Path | Contains |
|---|---|
| `media/`, `jobs/*/work/`, `jobs/*/out/` | your media, the transcript, the translation and the outputs |
| `logs/` | metadata only: ids, durations, counts, provider names, error types. Exceptions keep their traceback locally, which can include text a provider echoed back, so treat logs as private too |
| `audit/cloning-audit.jsonl` | consent records and voice ids, never audio or text |
| `scenshop.db` | job requests (options, not content), states, events and artifact descriptors |

Retention and `scenshop jobs purge` delete the first group; see
[Content, privacy and safety](../concepts/content-and-privacy.md).

## Output files

Outputs are named from the input file's stem and the target language:

| File | Created when |
|---|---|
| `<stem>.<lang>.srt`, `<stem>.<lang>.vtt` | subtitles requested (`--subs-format`) |
| `<stem>.<source>.srt`, `.vtt` | `--source-subs`, in each requested format |
| `<stem>.<lang>.dub.m4a` | dub requested: the mixed, loudness-normalised dub track |
| `<stem>.<lang><ext>` | video input with a dub or embedded (SRT) subtitles: the muxed video with the input's extension |
| `<stem>.report.json` | always; see [Job report](report.md) |

From the CLI the outputs are written to `-o DIR`, or next to the input. Through the API they are
artifacts you download from `/v1/jobs/{id}/artifacts/{artifact_id}`.

## Logs

The JSON log files rotate at `logging.file_max_mb` (5 MB) and keep `logging.file_backups` (5) old files.
`scenshop doctor --bundle diag.zip` writes a diagnostics archive for a bug report: `report.json` (hardware,
providers, which keys are set), `settings.json` (with keys redacted) and the JSON log files. It holds
**no media and no transcript**. The logs are metadata, but a local traceback can in rare cases quote
text a provider echoed back in an error, so skim them before you share the archive.
