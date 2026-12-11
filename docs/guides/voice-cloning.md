# Voice cloning

By default every speaker gets a **stock voice**. Cloning builds a synthetic voice from each speaker's
own speech, so the dub sounds like the people in the video. It is opt-in, needs consent, and is never
available for adult-rated jobs.

```sh
scenshop dub talk.mp4 --audio --to fr --yes --tts elevenlabs-tts --clone-voice --i-have-consent
```

## The rules

| Rule | Why |
|---|---|
| Both `--clone-voice` and `--i-have-consent` are required (API: `clone_voice` and `consent_acknowledged`) | cloning a voice needs the speaker's agreement; the flag is your statement that you have it |
| Refused for `--adult` jobs, up front (a CLI usage error, or `422 invalid_request` over the API) | it prevents making explicit content in a real person's voice |
| Needs a provider that can clone | `elevenlabs-tts` (instant voice cloning); there is no local option yet |
| Cloned voices are **deleted** from the provider when the job ends, including on failure and cooperative cancel | nothing is left on your account; after a hard kill the audit log shows any voice that was not deleted |
| Every step is written to `<data dir>/audit/cloning-audit.jsonl` | a record of consent and of the voice lifecycle; it is kept when jobs are purged |

The audit log is metadata only, one JSON line per event:

```json
{"ts": "2026-12-11T12:15:40+00:00", "event": "consent_recorded", "job_id": "…", "provider": "elevenlabs-tts", "speakers": 1, "consent": true}
{"ts": "…", "event": "voice_created", "job_id": "…", "provider": "elevenlabs-tts", "voice_id": "…"}
{"ts": "…", "event": "voice_deleted", "job_id": "…", "provider": "elevenlabs-tts", "voice_id": "…"}
```

Only clone voices you have the right to use, and only of people who agreed. The
[acceptable use](../concepts/content-and-privacy.md) policy applies.

## How a reference is chosen

For every speaker Scenshop cuts one clean reference clip from the **vocal stem** (the voice with music
removed), so the clone is not trained on background sound:

- the clip is built from that speaker's own continuous speech, preferring about 10 seconds,
  at least 6 seconds, and at most 15 seconds,
- clips that are too quiet or clipped are avoided,
- if nothing better than 3 to 6 seconds exists, the shorter clip is used and counted in
  `short_references` in the [report](../reference/report.md); quality drops,
- without separation there is no vocal stem, so the reference is cut from the full mix and the report
  sets `cloning_reference_unseparated: true`. Keep separation on for cloning.

A speaker with no usable reference keeps a stock voice, so a job with some unclear speakers still
finishes (`speakers_stock` in the report).

## Provider

Cloning is **cloud-only for now**: it uses ElevenLabs instant voice cloning. A local option (Chatterbox) is
in the provider registry but not shipped, because its pinned PyTorch conflicts with the diarization
extra ([ADR 0009](../adr/0009-voice-cloning.md)).

| Needs | Detail |
|---|---|
| `ELEVENLABS_API_KEY` | on a plan that includes **instant voice cloning** (checked with the Starter plan; the free plan does not include it) |
| `--tts elevenlabs-tts` | optional: with `--clone-voice` the job only considers providers that can clone |

Because the reference audio and the text leave the machine, a cloned job is never private. If your plan
does not include cloning, the job fails with `cloning_not_allowed` and a message that says so. Without a
key it stops with `provider_unavailable`. Professional voice cloning is not used.

## In the API

```json
POST /v1/jobs
{
  "media_id": "…",
  "outputs": {"dub_audio": true},
  "target_lang": "fr",
  "clone_voice": true,
  "consent_acknowledged": true,
  "providers": {"tts": "elevenlabs-tts"},
  "auto_confirm": true
}
```

Sending `clone_voice` without `consent_acknowledged`, or with `content_rating: "adult"`, is rejected
before any work starts with `422 invalid_request`. A [re-render](editing.md) of a cloned job clones again rather than keeping
voices around.
