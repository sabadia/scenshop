# Dubbed audio

```sh
scenshop dub talk.mp4 --audio --to es --yes
```

A dub does everything a subtitles job does, then speaks the translation: it separates the original
voices from the music, finds who speaks when, gives each speaker a voice, fits every clip into its
slot, mixes over the original background and normalises the loudness. Add `--subs` to get subtitles
from the same run.

## What you get

| Input | Outputs |
|---|---|
| Video | `talk.es.dub.m4a` (the dub on its own) and `talk.es.mp4`: the video stream copied, the dub as the **first, default audio track** tagged with its language, the original audio as a second track |
| Audio | `talk.es.dub.m4a` |

`--replace-original` drops the original audio track instead of keeping it as a second one. In the API
this is `keep_original_audio: false`.

## Install what a dub needs

```sh
uv tool install "scenshop[local-stt,local-tts,separation,diarization]"
scenshop models pull kokoro
scenshop models pull audio-separator
```

You can start with less: separation and diarization are optional and each is skipped when it is not
available, so `scenshop[local-stt,local-tts]` already produces a dub.

## Speed on different machines

Separation (BS-Roformer) is the heavy step, and it dominates a CPU-only run. Measured on a generated
20-second clip (see [Benchmarks](../benchmarks/README.md)):

| Machine | Separation time for 20 s of audio | Whole job |
|---|---|---|
| Apple M2 Pro (separation ran on the CPU) | about 37 s | about 65 s |
| 4-core CPU runner, no GPU | about 580 s (29 times real time) | about 10 minutes |
| NVIDIA GPU | not benchmarked yet | |

So on a CPU-only machine, try a first pass without it:

```sh
scenshop dub talk.mp4 --audio --to es --yes --no-separation --no-diarization
```

`--no-separation` mixes the dub **without** the original music and effects (and without the vocal
bleed under dubbed lines), so it is quick but plain. `--no-diarization` uses one voice for everyone.

## Voices

Each speaker gets a different stock voice. When there are several speakers, voices alternate female and
male so neighbours sound different. To use one voice for everyone:

```sh
curl -H "X-API-Key: $KEY" "localhost:8765/v1/voices?lang=es"      # find voice ids
scenshop dub talk.mp4 --audio --to es --voice ef_dora
```

| Provider | Voices | Quality | Cost |
|---|---|---|---|
| `kokoro` (local) | several per language for en, es, fr, hi, it, ja, pt, zh | good, fast, runs on CPU | free |
| `elevenlabs-tts` (cloud) | a set of premade voices | the most natural | about $0.04 per 1K characters |

Force a provider with `--tts NAME`. A target language that the preferred voice provider does not cover
moves on to one that does. Want each speaker to sound like themselves? See
[Voice cloning](voice-cloning.md).

## Speakers

Speaker detection uses pyannote community-1, a gated model:

1. create a Hugging Face account and a read token,
2. open <https://huggingface.co/pyannote/speaker-diarization-community-1> and accept the conditions
   **with that account**,
3. `export HF_TOKEN=...`.

Without the acceptance the job fails at the diarize stage with a message naming the model. Use
`--no-diarization` to skip it, or `SCENSHOP_PROVIDERS__DIARIZATION=none` to always skip.

## How well it stays in sync

Every translated line is written to a character budget for its time slot. Then each clip is measured:
shortened and re-synthesized if it is more than 18% too long (at most twice), sped up by at most 18%,
or, if it still would run into the next line, left in the original audio and flagged. See
[How it works](../concepts/how-it-works.md#fitting-a-clip-into-its-slot). The report records for every
line which strategy was used and `max_drift_s`, the largest leftover overrun.

To check a result without listening to all of it: look at `fit_strategies` in the report. Mostly
`none`, `borrow_gap` and `stretch` is a healthy dub; many `keep_original` means the target language is
much longer than the source or the speech was very fast, so edit the long lines
([Editing](editing.md)).

## Loudness and mixing

- The dub is mixed over the background stem with **sidechain ducking**: music and effects dip under the
  voice and recover in gaps.
- The original vocal stem stays at full level outside dubbed lines and is lowered by 18 dB under them,
  so laughs, breaths and other non-speech sounds survive.
- The result is normalised to **-16 LUFS** with true-peak limiting, then encoded as AAC. The report
  has `loudness_input_lufs` for the level before normalisation.

## Time stretching

Speed changes use Rubber Band when available (the ffmpeg `rubberband` filter, or the `rubberband`
program) and fall back to ffmpeg's `atempo`. `scenshop doctor` shows which. Rubber Band is GPL, so
Scenshop only ever runs it as a separate process and never links it.

## From the API

```json
POST /v1/jobs
{
  "media_id": "…",
  "outputs": {"dub_audio": true, "subtitles": true},
  "target_lang": "es",
  "keep_original_audio": true,
  "voice": null,
  "providers": {"tts": "kokoro", "separation": "audio-separator", "diarization": "none"},
  "max_cost_usd": 1.0,
  "auto_confirm": true
}
```

Artifacts of kind `dub_audio`, `dubbed_media`, `subtitles` and `report` are listed on the job and appear
as `artifact_ready` events as soon as each exists.
