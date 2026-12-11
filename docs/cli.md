# Using the CLI

Every command has `--help`; the full text of each is in the [CLI reference](reference/cli.md).

## Inspect a file

```sh
scenshop inspect talk.mp4 --detect      # streams, duration, language and confidence
```

## Translated subtitles

```sh
export ANTHROPIC_API_KEY=...            # or GOOGLE_API_KEY, OPENAI_API_KEY, or run Ollama
scenshop dub talk.mp4 --subs --to en
```

You are shown the detected language and the estimated cost and asked to confirm; `--yes` skips the
question. The result is an `.srt` file and, by default, a soft-subtitle track in the output video.
Add `--subs-format srt,vtt`, `--source-subs`, `--glossary "term=translation"` or `--max-cost 0.50`
as needed.

## Dubbed audio

```sh
scenshop dub talk.mp4 --audio --to es --yes
```

The dub is mixed over the original background, normalised to -16 LUFS and added as the first audio
track, with the original kept as a second track (`--replace-original` drops it). Two options trade
quality for speed on machines without a GPU: `--no-separation` skips the slow vocal/background
split and `--no-diarization` uses one voice for everyone.

## Fix a line and render again

```sh
scenshop jobs transcript <job>          # translated lines with ids
scenshop jobs edit <job> 3="better wording"
scenshop jobs rerender <job> --voice <voice-id>
```

Only subtitles, synthesis, fitting, mixing and muxing run again.

## Voice cloning

```sh
scenshop dub talk.mp4 --audio --clone-voice --i-have-consent
```

Use this only when every speaker agreed. It is refused for adult-rated jobs, needs an ElevenLabs key,
and the cloned voices are deleted when the job ends (see [ADR 0009](adr/0009-voice-cloning.md)).

## Models and housekeeping

```sh
scenshop models ls                      # what is on disk and what is missing
scenshop models pull kokoro             # download and verify
scenshop jobs ls                        # recent jobs
scenshop jobs purge --older-than 7d     # remove old jobs and unused uploads
scenshop doctor                         # hardware, tools, keys (only whether they are set)
```

Settings come from flags, then `SCENSHOP_*` environment variables, then a `.env` file and the user
config file. Use `__` for nesting, for example `SCENSHOP_RETENTION__DAYS=30`.
