# Architecture

Scenshop is a **hexagonal** (ports and adapters) application. One engine does the work; the CLI and
the REST API are thin shells around the same services, and every model or vendor sits behind a small
interface so it can be swapped, faked in tests, or loaded only when needed.

```mermaid
flowchart TB
    subgraph interfaces
        CLI[Typer + Rich CLI]
        API[FastAPI server]
    end
    subgraph services
        JM[JobManager]
        REG[providers registry]
        MM[ModelManager]
        VO[voices, transcript, retention]
    end
    ENG[engine: planner, stages, fitting, mixing]
    PORTS[ports: Protocol interfaces]
    DOM[domain: Pydantic models, enums, policy]
    ADP[adapters: ffmpeg, whisper, kokoro, ...]
    CLI --> JM
    API --> JM
    JM --> ENG
    REG -.-> ADP
    ENG --> PORTS
    ADP --> PORTS
    PORTS --> DOM
    ENG --> DOM
```

## The layers

`domain` ← `ports` ← `engine` ← `services` ← `interfaces`, where an arrow means "may import". The rule is
**enforced in CI** by import-linter with three contracts:

1. *Layered architecture*: a layer imports only from the layers beneath it.
2. *Adapters depend only on domain and ports*: an adapter never imports the engine, services, interfaces
   or the hardware module.
3. *Core and interfaces never import adapters directly*: adapters are found through entry points.

| Package | Responsibility | May do I/O |
|---|---|---|
| `scenshop.domain` | pure Pydantic models and enums: media, transcript, dubbing units, jobs, events, errors, policy, the provider catalogue | no |
| `scenshop.ports` | `typing.Protocol` interfaces: `SpeechToText`, `Diarizer`, `Separator`, `Translator`, `Synthesizer`, `VoiceCloning`, `TimeStretcher`, `MediaToolkit`, `JobStore`, `ModelManaged` | no |
| `scenshop.engine` | the pipeline: planner, one class per stage, segmentation, the fitting algorithm, subtitles, cost estimation, cloning flow, checkpoints | only through ports |
| `scenshop.services` | what both front ends call: `JobManager` (queue, worker processes, cancel, resume), the SQLite store, media registry, retention, model manager, voices, system report | yes |
| `scenshop.interfaces` | `cli/` (Typer commands, Rich progress) and `api/` (app factory, routers, schemas, problem+json, SSE) | yes |
| `scenshop.adapters` | the vendor code: ffmpeg, Whisper variants, Groq, pyannote, audio-separator, Kokoro, ElevenLabs, the translators | yes |
| `scenshop.hardware` | probes CUDA, MPS, MLX and ffmpeg encoders; maps profile + hardware + keys to a provider per stage | yes |
| `scenshop.observability` | Logfire setup, sanitised exceptions, request spans; outside the layers on purpose | yes |
| `scenshop.speech`, `scenshop.translate`, `scenshop.eval` | helpers shared by adapters and the engine: Whisper post-processing, translation prompts and parsing, benchmark metrics | no |

## Providers are plugins

Adapters register under the entry-point group `scenshop.providers` in `pyproject.toml`
(`kokoro = "scenshop.adapters.tts.kokoro:KokoroSynthesizer"`). `load_provider(name)` imports one **only when
it is needed**, so a missing optional dependency never breaks startup or `doctor`. The static catalogue in
`domain/providers.py` describes each provider (kind, local or cloud, licence, accelerators, languages,
required keys and modules, whether it may see explicit content, price), and `hardware/selection.py` ranks
the candidates. See [Adding a provider](adding-a-provider.md).

## Jobs and processes

```mermaid
sequenceDiagram
    participant C as Client (CLI or API)
    participant M as JobManager
    participant S as SQLite store
    participant W as Worker process
    C->>M: submit(request)
    M->>S: save job (queued)
    M->>W: spawn, one process per job
    W-->>M: events over a queue
    M->>S: persist event (seq)
    M-->>C: fan out to subscribers
    C->>M: cancel
    M->>W: cooperative stop, then terminate
```

- **One process per job.** A crash or an out-of-memory in a model cannot take the server down, and memory
  and GPU memory return to the system when the job ends. `jobs.max_concurrent_jobs` limits how many run.
- **Events** are numbered, stored, then fanned out, which is what lets an SSE client reconnect and replay.
- **Checkpoints.** Every stage writes `<stage>.checkpoint.json` into the job's work folder; resume and
  re-render start from the first stage whose checkpoint is missing or invalidated.
- **Restart safety.** On start, jobs left running by a previous process are marked `interrupted`.
- **Cancellation** is cooperative (checked between and inside stages), then a hard terminate after a
  grace period.

## The pipeline

The planner turns a request into the stages needed (subtitles-only jobs skip separation, synthesis,
fitting and mixing). The 13 stages and the fitting algorithm are described in
[How it works](../concepts/how-it-works.md). Each stage is a class with `run(ctx)`, a typed output model
stored in the context, and a progress callback; the engine never knows which vendor ran it.

## Errors and privacy by construction

- Failures raise `ScenshopError` with a stable `ErrorCode` (the [table](../reference/errors.md)); the API
  maps codes to HTTP statuses in one place.
- Exceptions that reach telemetry are replaced with `SanitizedError("<Type> code=<code> stage=<stage>")`,
  so a provider that echoes content in an error message cannot leak it.
- API problem responses, events, logs and `report.json` carry metadata only, enforced by tests that
  mutate the code to prove they would catch a leak.

## Decisions

The reasoning behind the main choices is in the [ADRs](../adr/README.md): hexagonal layout, model
licensing, the job runner, the sync strategy, logging and privacy, adult content and cloning policy,
translation providers, recognition spikes, and voice cloning.
