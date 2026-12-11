# Getting started

This walk-through takes you from a fresh install to translated subtitles and a dubbed audio track.
It uses a short clip of your own; any video or audio file works.

## 1. Install and check

```sh
uv tool install "scenshop[local-stt,local-tts,separation]"
scenshop --version
scenshop doctor
```

`scenshop doctor` is the first thing to run when anything looks wrong. It shows:

- the **hardware** it found (CPU cores, RAM, NVIDIA or Apple accelerators),
- **ffmpeg**: version, the hardware encoders that actually work, and whether the `rubberband` filter
  and `loudnorm` are available,
- the **data directory**,
- which **API keys** are set (only whether, never the values),
- a **providers table**: for each stage, which provider a job would use and why the others were
  skipped.

You need `ffmpeg` on your `PATH`. Without `rubberband` Scenshop falls back to ffmpeg's `atempo`
filter, which is fine for the small speed changes it makes.

## 2. Choose where the work runs

Scenshop is hybrid. Nothing needs a cloud account, but a key makes some things faster or better.

| You have | Do this |
|---|---|
| Nothing but a laptop | install `local-stt` plus a local translator (Ollama, or `local-mt` with a converted model), run with `--profile local`; use `--no-separation` for speed |
| A Groq key | `export GROQ_API_KEY=...`: fast, cheap speech recognition, no GPU needed |
| An Anthropic, Google or OpenAI key | `export ANTHROPIC_API_KEY=...` (or `GOOGLE_API_KEY`, `OPENAI_API_KEY`): translation |
| An ElevenLabs key | `export ELEVENLABS_API_KEY=...`: natural cloud voices, and voice cloning on a plan that has it |
| Ollama running | translation stays on your machine (`SCENSHOP_OLLAMA_MODEL`, default `qwen3:8b`) |
| An NVIDIA GPU | use the [CUDA image](guides/docker-gpu.md) or install with the extras and CUDA PyTorch |
| Apple silicon | `uv tool install "scenshop[mlx,local-tts,separation]"` |

Keys can live in the environment or in a `.env` file in the directory you run from. See
[Configuration](reference/configuration.md).

## 3. Look at your file

```sh
scenshop inspect talk.mp4 --detect
```

This prints the container, the streams (codec, channels, duration) and, with `--detect`, the spoken
language with a confidence score. `--detect` loads a speech model, so the first run downloads it.

## 4. Translated subtitles

```sh
scenshop dub talk.mp4 --subs --to es
```

Scenshop will:

1. detect the language and show it with the confidence and the **estimated cost**,
2. ask you to confirm (use `--yes` to skip, or `--from en` to state it yourself),
3. transcribe with word timestamps, split the speech into subtitle-sized units, translate them, and
   write `talk.es.srt` next to the input,
4. embed the subtitles as a soft track in `talk.es.mp4` (use `--no-embed` to skip).

Add `--subs-format srt,vtt` for both formats, `--source-subs` to also keep the original-language
subtitles, and `--glossary "Meister=Maestro"` to force how a term is rendered.

## 5. A dubbed audio track

```sh
scenshop dub talk.mp4 --audio --to es --yes
```

This adds: separating the voices from the music and effects, detecting who speaks when, a voice per
speaker, fitting each clip into its time slot, mixing over the background and loudness-normalising.
You get `talk.es.dub.m4a` and, for video input, `talk.es.mp4` with the dub as the default audio track
and the original as a second track.

On a CPU-only machine separation is the slow part. Two switches trade quality for speed:

```sh
scenshop dub talk.mp4 --audio --to es --yes --no-separation --no-diarization
```

## 6. Read the report

Every job writes `talk.report.json` next to its outputs. It contains timings per stage, the estimated cost and
which provider did what, how many lines needed shortening or speeding up, and the largest sync drift.
It never contains any text from the media. See [Job report](reference/report.md).

## 7. Run it as a service

```sh
scenshop serve                       # http://127.0.0.1:8765
```

Open <http://127.0.0.1:8765/docs> for the interactive API documentation. Continue with the
[REST API guide](api.md).

## Where next

- [How it works](concepts/how-it-works.md): the pipeline, checkpoints and job states.
- [Providers and profiles](concepts/providers.md): how Scenshop picks what runs where.
- [Subtitles](guides/subtitles.md) and [dubbing](guides/dubbing.md) in depth.
- [Troubleshooting](troubleshooting.md) when something does not work.
