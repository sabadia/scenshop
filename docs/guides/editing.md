# Editing and re-rendering

Machine translation is rarely perfect. Instead of running the whole job again, fix the lines you do
not like and **render again**. Recognition, speaker detection, separation and translation are not
repeated: only subtitles, synthesis, fitting, mixing and muxing run, because only their inputs changed.

## From the command line

```sh
scenshop jobs transcript <job>              # the translated lines, with ids
```

```text
 id   time     speaker     original                                 es
  0     0.0s   SPEAKER_00  Welcome to the gardening club.           Bienvenidos al club de jardinería.
  1     3.4s   SPEAKER_01  We all meet on Thursday evenings.        Nos reunimos todos los jueves por la tarde.
  2     8.2s   SPEAKER_00  Who is bringing the tomatoes this week?  ¿Quién trae los tomates esta semana?
```

```sh
scenshop jobs edit <job> 1="Nos vemos cada jueves por la tarde." 2="¿Quién trae los tomates?"
scenshop jobs rerender <job>                # or: --voice <voice-id> to change the voice
```

- `<job>` can be a unique prefix of the job id.
- Each edit is `id=new text`. The id is the `unit_id` from `jobs transcript`. Text must not be empty
  and is limited to 2000 characters per line.
- `--json` on `jobs transcript` prints machine-readable output with a `source_text` field too, so a
  review tool can show the original beside the translation.
- Edits are stored right away but only take effect on `rerender`, so you can fix many lines first.
- `rerender --voice` uses one voice for every speaker; omit it to keep the current voices.

## Over the API

```http
GET  /v1/jobs/{id}/transcript
PUT  /v1/jobs/{id}/transcript      {"lines": [{"unit_id": 1, "text": "Nos vemos cada jueves."}]}
POST /v1/jobs/{id}/rerender        {"voice": null}
```

`GET` returns the lines in order:

```json
{
  "target_lang": "es",
  "lines": [
    {"unit_id": 1, "start": 3.4, "end": 7.85, "speaker": "SPEAKER_01",
     "source_text": "We all meet on Thursday evenings.",
     "text": "Nos reunimos todos los jueves por la tarde.",
     "edited": false, "refused": false}
  ]
}
```

`PUT` returns the updated transcript. `POST …/rerender` returns the job (state `queued`); follow it with
the [events stream](../reference/events.md) as for any job, and download the refreshed artifacts when it
succeeds.

## Rules

- The job must be **finished**: `succeeded`, or `failed`, `cancelled` or `interrupted` after a
  translation exists. Editing a running job returns `409 job_state_conflict`.
- A line a provider **refused** (`refused: true`) keeps the original audio until you give it text.
  Once you edit it, it becomes dubbable. This is the way to handle content a cloud provider would not
  translate: type the line yourself, then re-render.
- A job that used **voice cloning** clones again on re-render, with the same consent and audit rules.
- Subtitles are rebuilt from the edited text, so the `.srt` and `.vtt` files change too.
- Edited text still has to fit its time slot. A longer line may be sped up (at most 18%), and one that
  cannot fit keeps the original audio, as in a normal run.

## A good loop

1. Run the job with `--subs --audio`.
2. Read `jobs transcript`, fix names, idioms and over-long lines.
3. `rerender`. Listen to the changed lines only: the report's `fit_strategies` tells you if any line
   still had to be kept as original audio.
4. Repeat. Each re-render takes the time of synthesis and mixing, not the whole pipeline.
