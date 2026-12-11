# FAQ

## Basics

**What does Scenshop actually produce?**
Translated subtitle files (`.srt`, `.vtt`), a dubbed audio track (`.dub.m4a`), and for video input a copy of
the video with those added as tracks. The picture is never re-encoded.

**Does it work offline?**
Yes, with `--profile local` and the local models downloaded (`scenshop models pull`). Nothing then leaves
the machine. Translation needs a local model: Ollama or MADLAD-400.

**How many languages?**
Recognition covers about 100 (Whisper). Translation depends on the model, and is broad with the cloud
models. Local voices cover fewer: Kokoro speaks English, Spanish, French, Hindi, Italian, Japanese,
Portuguese and Chinese; ElevenLabs covers many more. `GET /v1/languages` lists what the speech models
understand.

**Can I dub into a language the local voices do not cover?**
Yes, with a cloud voice provider (ElevenLabs). The job picks a provider that covers the target language.

**What does it cost?**
Local processing is free. Cloud calls are priced by the provider, and Scenshop shows an estimate before it
spends anything. Translating a 10-minute video costs roughly a cent; ElevenLabs voices add about $0.35 for the
same video. `--max-cost` is a hard stop. The numbers are list-price estimates, not invoices.

## Quality

**Why does a line keep the original voice?**
Either no permitted translator would translate it, or the translated line could not be fitted into its slot
even after shortening, speeding up and borrowing silence. The [report](reference/report.md) lists them. Edit
the text and [re-render](guides/editing.md).

**The dub sounds rushed.**
The target language is longer than the source. Lines are shortened to a time budget and sped up by at most 18%;
beyond that the original audio is kept. Edit the long lines.

**Can I choose the voice?**
`--voice <id>` uses one voice for everyone (`GET /v1/voices` lists ids). By default every speaker gets a
different stock voice. [Cloning](guides/voice-cloning.md) uses the speakers' own voices, with consent.

**Is the music kept?**
Yes, when separation is on: the dub is mixed over the original music and effects, which dip under the voice.
With `--no-separation` there is no background to keep.

## Privacy and safety

**What leaves my machine?**
Only what the providers you chose need: a cloud speech model receives audio, a cloud translator receives
text, a cloud voice receives text (and a reference clip when cloning). `--profile local` sends nothing.
Telemetry never contains content; see [Content, privacy and safety](concepts/content-and-privacy.md).

**Can I process adult content?**
Lawful content involving consenting adults, yes. Mark the job `--adult` so it is routed to providers that
allow it (local ones by default). Cloning is refused for those jobs. Never use Scenshop with material
involving minors or non-consensual acts.

**Does it keep my files?**
Uploads, intermediate files and outputs live in the data directory for `retention.days` (7), then are
deleted. `scenshop jobs purge` removes them sooner, and `retention.delete_media_on_success` removes the
upload of a succeeded job at the next retention sweep. Files you registered from disk are never deleted.

## Running it

**Do I need a GPU?**
No. Everything runs on a CPU; separation is the slow step (use `--no-separation` for a quick result). An
NVIDIA GPU or Apple silicon makes it fast.

**Can I run several jobs at once?**
Through the API, yes: `jobs.max_concurrent_jobs` (default 1) controls how many run in parallel, and the rest
queue.

**A job was interrupted. Is the work lost?**
No. Finished stages are checkpointed. `scenshop jobs resume <id>` continues from the last good stage.

**Does it have a web interface?**
Not in this repository: it is the backend. The REST API and its OpenAPI contract are designed for a future
app (a Flutter client is planned).

**How do I use it from another language?**
Generate a client from `openapi.json` (every release attaches it) or call the REST API directly; see
[Using the REST API](api.md).

## Project

**Which licence?**
Apache-2.0. Default model weights are chosen to be commercially usable; GPL tools are only run as separate
processes.

**How stable is it?**
1.0 and up follow semantic versioning with a written [stability policy](stability.md).

**How do I report a bug or a vulnerability?**
Bugs: open an issue with the output of `scenshop doctor --bundle`. Vulnerabilities: privately, as described in
`SECURITY.md`.
