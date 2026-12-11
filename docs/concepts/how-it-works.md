# How it works

A job takes one media file and a request (which outputs, which target language, which options) and
runs a **pipeline of stages**. The pipeline is the same whether you start it from the CLI or the
REST API.

```mermaid
flowchart TD
    P[probe] --> X[extract_audio]
    X --> D[detect_language]
    D -->|you confirm, or --yes| S[separate]
    S --> T[transcribe]
    D --> T
    T --> DI[diarize]
    DI --> SG[segment]
    T --> SG
    SG --> TR[translate]
    TR --> SU[subtitles]
    TR --> SY[synthesize]
    SY --> F[fit]
    F --> M[mix]
    M --> MX[mux]
    SU --> MX
```

## The stages

| # | Stage | What it does | Needed for |
|---|---|---|---|
| 1 | `probe` | ffprobe: streams, duration, whether there is video | always |
| 2 | `extract_audio` | 16 kHz mono for recognition, 48 kHz stereo for separation and mixing | always |
| 3 | `detect_language` | identifies the spoken language on speech-only windows, then asks you to confirm | always |
| 4 | `separate` | splits vocals from music and effects (BS-Roformer) | dub, when a separator is available |
| 5 | `transcribe` | speech to text with word timestamps; filters hallucinated text on non-speech | always |
| 6 | `diarize` | works out who speaks when (pyannote) | dub, when a diarizer is available |
| 7 | `segment` | one **dub unit** per speech segment, with a time budget | always |
| 8 | `translate` | translates every unit with a length budget, glossary and neighbouring context | always |
| 9 | `subtitles` | line-breaks and writes SRT and/or VTT | subtitles |
| 10 | `synthesize` | one voice per speaker, one clip per unit | dub |
| 11 | `fit` | makes every clip fit its slot | dub |
| 12 | `mix` | places clips on a timeline over the background, ducks, normalises loudness | dub |
| 13 | `mux` | writes the output container (video input only) | video with dub, or subtitles to embed |

The planner drops stages the request does not need: a subtitles-only job never separates, synthesizes,
fits or mixes, and an audio-only file is delivered as the dub track itself, with no mux. Separation and
diarization are skipped, not failed, when no provider is available or you pass `--no-separation` or
`--no-diarization`.

## Language detection and confirmation

Detection looks at speech-only windows, so music or silence does not skew it. Then one of three
things happens:

- you passed `--from LANG` (API: `source_lang`): that language is used and detection is only recorded,
- you passed `--yes` (API: `auto_confirm`): the detected language is used, **unless confidence is
  below 0.6**, in which case the job fails with `language_not_detected` and asks for `--from`,
- otherwise the job moves to `awaiting_confirmation` and emits the detection with a cost estimate. The
  CLI asks you; the API waits for `POST /v1/jobs/{id}/confirm`.

A dub into the language the audio is already in is rejected with `invalid_request`.

## Dub units and time budgets

Each non-empty transcript segment becomes a **dub unit**. A unit has the time the speaker actually
used (`start` to `end`) and a **budget**: it may extend into the silence after it, up to 2 seconds and
never closer than 50 ms to the next unit. The budget is what the translation is written to fit and
what the synthesized clip has to fit into.

## Translation with length budgets

The translator is told how many characters each line may have, derived from the unit's duration and
the target language's speaking rate. It also sees the neighbouring lines for context and your
glossary. The result is structured output, one translated line per unit, so a line is never merged,
split or lost. If a provider refuses a line, only that line moves to the next permitted provider; see
[Content and privacy](content-and-privacy.md).

## Fitting a clip into its slot

No commercially usable open voice model reliably hits a target duration, so Scenshop fits clips after
the fact ([ADR 0004](../adr/0004-sync-strategy.md)). For each unit:

1. **Shorten.** While the clip is more than 18% longer than the budget, ask the translator for a
   shorter line (at most two retries) and synthesize again.
2. **Keep or borrow.** If the clip fits the speaker's own time it is kept as is. If it fits the
   budget it is kept and borrows the silence after the line.
3. **Speed up.** Otherwise it is time-stretched by the ratio needed, **never more than 18%**, using
   Rubber Band (the ffmpeg `rubberband` filter or the `rubberband` CLI), or `atempo` when neither is
   present.
4. **Give up gracefully.** If it would still overrun the free time before the next line by more than
   0.6 seconds, the original audio is kept for that line and it is flagged in the report. A dubbed
   clip is never allowed to talk over the next one.

Every unit's strategy (`none`, `borrow_gap`, `stretch`, `retranslate`, `keep_original`) and its drift
is recorded in the [report](../reference/report.md).

## Mixing

Clips are placed on a timeline, mixed over the background stem with sidechain ducking so the music dips
under the voice, and normalised to -16 LUFS (two-pass `loudnorm`). When a vocal stem exists it is kept
at full level **outside** the dubbed lines and attenuated by 18 dB inside them, so laughs, breaths and
other non-speech sounds are not lost when the dialogue is replaced. The result is encoded as AAC and,
for video input, muxed with the video stream copied untouched.

## Checkpoints and resuming

Every stage writes a checkpoint into the job's `work/` directory, keyed by the inputs that matter to
it. That gives you three things:

- **Resume.** If the process dies, the server restarts or you cancel, the job goes to `interrupted`,
  `failed` or `cancelled`, and `scenshop jobs resume <id>` (or `POST /v1/jobs/{id}/resume`) continues
  from the last good stage. The report lists `resumed_stages`.
- **Edit and re-render.** Change a translated line, then render again: only `subtitles`, `synthesize`, `fit`,
  `mix` and `mux` run, because their inputs changed.
- **Cheap retries.** A failure in synthesis never repeats recognition or translation.

## Job states

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> probing
    probing --> awaiting_confirmation: language needs confirming
    probing --> running
    awaiting_confirmation --> running: confirm
    running --> succeeded
    running --> failed
    queued --> cancelled
    running --> cancelled
    running --> interrupted: restart or crash
    interrupted --> queued: resume
    failed --> queued: resume
    cancelled --> queued: resume
```

`succeeded`, `failed` and `cancelled` are terminal; `interrupted` is set when the process stopped
while a job was running and can always be resumed.

## Events

Both interfaces consume the same event stream: `stage_progress`, `state_changed`,
`awaiting_confirmation`, `artifact_ready` and `failed`. The worker runs each job in its own spawned
subprocess and pushes events through a queue; the job manager stores every event with a monotonic
sequence number and fans it out to subscribers, which is why a client can reconnect and replay from
`Last-Event-ID`. See [Events](../reference/events.md).

## Architecture in one paragraph

A hexagonal core: `domain` (pure models) ← `ports` (interfaces) ← `engine` (the pipeline) ←
`services` (job manager, worker, stores) ← `interfaces` (CLI and API). Vendors live in `adapters`,
which depend only on the domain and the ports and are loaded lazily, so installing without an extra
never imports its library. The layer rules are enforced in CI. See
[Architecture](../development/architecture.md) and [ADR 0001](../adr/0001-hexagonal-architecture.md).
