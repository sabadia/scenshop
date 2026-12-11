# Translated subtitles

Subtitles-only jobs are the cheapest and fastest way to use Scenshop: they need speech recognition and
a translator, and nothing else. No separation, no voices, no mixing.

```sh
scenshop dub talk.mp4 --subs --to es
```

## What you get

| Output | Option |
|---|---|
| `talk.es.srt` | the default format |
| `talk.es.vtt` | add `--subs-format srt,vtt` |
| `talk.en.srt` | `--source-subs`: subtitles in the language that was spoken |
| `talk.es.mp4` | video input: the video with the SRT subtitles embedded as a soft track (`--no-embed` to skip; embedding needs `srt` among the formats) |

Soft subtitles are a separate stream the player can switch on and off, so the picture is not
re-encoded: the video stream is copied untouched. In MP4-family files the track is `mov_text`, in WebM it is
WebVTT, and otherwise (Matroska) SRT. The embedded track is marked as the default when no dub is added.

Audio-only inputs get the subtitle files and no muxed file.

## How lines are written

Subtitle cues are built from the translated dub units with these rules, which you do not need to tune:

- at most **42 characters per line** and **2 lines per cue**, broken at natural boundaries,
- a cue is shown for at least **0.6 seconds**,
- cues keep the source timing, so they stay in sync with the speech and never overlap.

## The translator

The first translator that is configured and allowed is used:

| Order (hybrid) | Provider | You need |
|---|---|---|
| 1 | `anthropic-haiku` | `ANTHROPIC_API_KEY` |
| 2 | `gemini-flash` | `GOOGLE_API_KEY` |
| 3 | `openai-mini` | `OPENAI_API_KEY`, optionally a different `SCENSHOP_OPENAI_BASE_URL` |
| 4 | `ollama` | a running Ollama (`SCENSHOP_OLLAMA_MODEL`, default `qwen3:8b`) |
| 5 | `madlad400` | `scenshop[local-mt]` and a converted model in `SCENSHOP_MADLAD_MODEL_DIR` |

With `--profile local` only the last two are used. Force one with `--translator NAME`. If a provider
refuses some lines, only those lines are retried on the next allowed provider and nothing is dropped
or reworded. See [Content, privacy and safety](../concepts/content-and-privacy.md).

Any OpenAI-compatible service works as `openai-mini`. For example Groq:

```sh
export OPENAI_API_KEY=$GROQ_API_KEY
export SCENSHOP_OPENAI_BASE_URL=https://api.groq.com/openai/v1
export SCENSHOP_OPENAI_MODEL=openai/gpt-oss-120b
scenshop dub talk.mp4 --subs --to es --translator openai-mini
```

## Speech recognition

On a machine with an NVIDIA GPU Scenshop uses WhisperX or faster-whisper locally; on Apple silicon
mlx-whisper; on a CPU-only machine with a Groq key it uses Groq (about $0.04 per audio hour), otherwise
faster-whisper on the CPU. Choose with `--stt NAME` or `SCENSHOP_STT_MODEL` for the model size.

Recognition ignores non-speech: voice-activity gating and hallucination filters stop Whisper from
inventing text on music, breathing or silence. The report shows how many segments were kept and dropped.

## Glossary and context

Pin the translation of names and terms:

```sh
scenshop dub talk.mp4 --subs --to de --glossary "Scenshop=Scenshop" --glossary "board=Vorstand"
```

Each entry is `source term=required rendering` and is repeatable. In the API it is the `glossary` object.
Translation also sees the neighbouring lines, so pronouns and short answers are translated in context.

## Cost and limits

The estimate shown at confirmation covers speech recognition (if cloud) and translation tokens.
`--max-cost 0.25` stops the job if the estimate is above that; it is checked after language detection, so a cloud detection call may already have happened. Translating a 10-minute
video with a cloud model costs on the order of a cent.

## From the API

```json
POST /v1/jobs
{
  "media_id": "…",
  "outputs": {"subtitles": true},
  "target_lang": "es",
  "subtitle_formats": ["srt", "vtt"],
  "source_subtitles": true,
  "embed_subtitles": true,
  "glossary": {"board": "Vorstand"},
  "auto_confirm": true
}
```

The subtitle files are artifacts of kind `subtitles`, with their `language` set.
