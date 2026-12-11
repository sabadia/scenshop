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

## Reading the CI report (`ci-ubuntu-cpu`, GitHub runner, 4 CPUs, no GPU)

- Same targets met (drift 0 ms, -16.0 LUFS, background 99.9%). This was a cold run: models were
  downloaded during it, so wall time is inflated.
- **Separation took 580 s for 20 s of audio** (about 29x real time) on 4 CPU cores. BS-Roformer is
  a heavy model, and on CPU-only machines it dominates everything else (STT 2.4 s, synthesis
  2.4 s, mix 2.0 s). Use `scenshop dub --no-separation` to skip it: the dub is then mixed without
  the original music and effects, which is the trade-off to weigh. A lighter separation model is
  the obvious follow-up.
- The whole-script `Dub round-trip WER` of 30.8% in this file is a harness artefact, not a quality
  problem: Whisper on Linux produced two units instead of three, so the dub spoke two of the
  three scripted lines but was scored against all three. The script now scores against the lines
  actually used. Reports produced before that fix (this one) carry the old figure.
