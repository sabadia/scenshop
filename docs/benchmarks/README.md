# Benchmarks

`scripts/bench_dub.py` runs the real dubbing pipeline (Whisper, BS-Roformer separation, Kokoro,
ffmpeg) on a 20 s clip generated on the spot and records sync drift, loudness, background
preservation, round-trip word error rate, real-time factor and per-stage seconds. Each run writes
`<label>.json` (machine readable) and `<label>.md` (this folder's reports).

```sh
make bench LABEL=my-machine KOKORO_DIR=/path/with/kokoro-files
```

The script exits non-zero when a target is missed (drift p95 under 150 ms, loudness -16 +/- 1 LUFS,
background still audible, no unit falling back to the original audio), so the nightly workflow can
fail on regressions. Translation is scripted: these numbers say nothing about translation quality.

## Reading the first report (`m2-pro-cpu`)

- All quality targets are met with room to spare on the generated clip. The clip is easy by design
  (clean synthetic speech, one speaker, a steady chord as music); real programmes will be harder,
  so treat these as regression guards rather than absolute quality claims.
- Time is dominated by **separation** (about 37 s for 20 s of audio) and the first Whisper call
  (model load plus language detection, about 22 s). Synthesis, fitting and mixing together take
  about 4 s. Separation ran on CPU although MPS was available; whether the MPS path is faster and
  correct has not been measured yet.
- The wall time includes one-off model loads, so the real-time factor falls on longer inputs.
