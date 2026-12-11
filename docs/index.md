# Scenshop

Scenshop is a dubbing engine for video and audio. Point it at a file and it detects the spoken
language, asks you to confirm it, then produces a **dubbed audio track** and/or **translated
subtitles** in the language you choose, keeping the original music and effects.

One engine, two interfaces:

- **`scenshop`**, a command line with live progress.
- **`scenshop serve`**, a REST API with server-sent progress events, job ids, cancellation and an
  OpenAPI 3.1 contract, built for app clients.

## What it does

- **Hybrid by design.** Local models (Whisper family, Kokoro, pyannote, BS-Roformer) with optional
  low-cost cloud providers (Groq, ElevenLabs, Claude, Gemini, OpenAI-compatible gateways).
- **Hardware aware.** It probes CUDA, Apple MPS/MLX and ffmpeg encoders and falls back to the CPU.
  `scenshop doctor` shows what it found.
- **Sync that sounds natural.** Translation is length-budgeted per line, clips are fitted with a
  gentle speed change, and a clip never runs into the next line.
- **Cost aware.** A preflight estimate is shown before anything is spent, and `--max-cost` stops a
  job at your limit.
- **Private.** Transcript text, audio and frames never reach logs or telemetry. Finished jobs are
  removed after a retention period.
- **Adult-content aware.** Jobs carry a content rating; explicit content only goes to providers
  cleared for it (by default, local ones).
- **Voice cloning, opt-in.** Needs explicit consent, is refused for adult-rated jobs, and the
  cloned voices are deleted afterwards.

## Where to go next

| I want to... | Read |
|---|---|
| try it in five minutes | [Getting started](getting-started.md) |
| install it (PyPI, Docker, standalone bundle) | [Install](install.md) |
| understand what happens to my file | [How it works](concepts/how-it-works.md) |
| make subtitles | [Translated subtitles](guides/subtitles.md) |
| make a dubbed track | [Dubbed audio](guides/dubbing.md) |
| fix a line and render again | [Editing and re-rendering](guides/editing.md) |
| clone voices, with consent | [Voice cloning](guides/voice-cloning.md) |
| run jobs, cancel, resume, clean up | [Jobs](guides/jobs.md) |
| run it on a GPU or in a container | [Docker, GPU and Podman](guides/docker-gpu.md) |
| build an app on the API | [Using the REST API](api.md), [Events](reference/events.md) |
| choose providers, keep content private | [Providers](concepts/providers.md), [Content, privacy and safety](concepts/content-and-privacy.md) |
| look up an option, an error, a file | [Configuration](reference/configuration.md), [Error codes](reference/errors.md), [Job report](reference/report.md), [Files](reference/files.md) |
| fix a problem | [Troubleshooting](troubleshooting.md), [FAQ](faq.md) |
| contribute | [Contributing](development/contributing.md), [Architecture](development/architecture.md) |

What has been checked, and what has not: [Security review](security-review.md), [soak testing](soak.md),
[benchmarks](benchmarks/README.md). Why it is built this way: the [decision records](adr/README.md).

!!! warning "Acceptable use"
    Use Scenshop only with media you have the right to process, and only with lawful content
    involving consenting adults. Do not use it with material depicting minors or non-consensual
    acts. Voice cloning requires the explicit consent of the voice owner.
