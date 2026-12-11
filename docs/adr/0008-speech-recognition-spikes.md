# 0008 — Spikes: Parakeet, whisper.cpp and a local content-rating classifier

**Status:** Accepted (2026-12-11). Desk research only: no code was run, and the numbers below are
third-party figures, not measurements on scenshop's own clips.

## Context
Three optional speed or safety ideas were parked until the dub pipeline was real. The first
benchmark (`docs/benchmarks/m2-pro-cpu.md`) shows where time goes on a 20 s clip: separation
(37 s) and the first Whisper call (22 s, model load plus language detection) dominate; STT proper
took 1.9 s. Any speech-to-text swap has to be judged against that.

## Decisions

### NVIDIA Parakeet-TDT-0.6B-v3 (and parakeet-mlx): **defer**
- Covers 25 European languages only, with automatic language detection. It cannot replace Whisper
  for Japanese, Chinese, Korean, Hindi or Arabic, which are core dubbing sources, so it could only
  ever be a fast path for a subset of inputs.
- Published English results favour it (Open ASR Leaderboard average WER about 6.3% against about
  7.8% for Whisper large-v3-turbo, and a far higher throughput figure). A one-clip third-party run
  on an M4 showed parakeet-mlx about 2x faster than mlx-whisper, while another user reported the
  opposite on multi-speaker recordings with VAD. There is no clean multilingual head-to-head.
- The licence text differs by channel: the Hugging Face card says CC-BY-4.0, NVIDIA's catalog page
  refers to its open model licence. That is acceptable for an Apache-2.0 project but must be
  re-read at adoption time.
- STT is 1.9 s of a 65 s job today, so even a large speed-up barely moves the total. Revisit if
  transcription becomes the bottleneck (long inputs on CPU hosts) or after word-level timing and
  language-detection quality are compared on our own clips.

### whisper.cpp with Metal / Core ML: **reject for now**
- Third-party Apple Silicon comparisons are inconsistent (Core ML encoder gains quoted anywhere
  from 15-20% to about 3x; Metal whisper.cpp versus mlx-whisper within noise on one short clip).
  No controlled study was found.
- It would add a native build or binary dependency for a path (`mlx-whisper`) that already works
  on Apple Silicon and is not the bottleneck. faster-whisper covers CUDA and CPU.
- Reopen only if mlx-whisper proves unstable or lacks a model we need.

### Local content-rating classifier (suggest `adult` up front): **defer, design recorded**
- The only candidate found, `Falconsai/nsfw_image_detection`, is Apache-2.0 but is a community
  fine-tune of a ViT with no published training-data audit and only two labels (normal/nsfw).
- Frame-based detection means decoding and scoring video frames, which is a privacy-relevant
  operation on exactly the content ADR 0006 treats as sensitive, and it needs its own false
  positive/negative evaluation set that the repository must not store.
- Today the user states the rating (`--adult`), and a cloud refusal already promotes a job to adult
  routing (ADR 0006/0007). That fails safe, so there is no urgent gap.
- If built later: local only, opt-in, a suggestion that never overrides the user, run on a few
  sampled frames, no frames or scores persisted, with a documented evaluation.

### Defaults re-validated (M7 exit criterion)
Measured by `scripts/bench_dub.py` on the M2 Pro and on a GitHub CPU runner
(`docs/benchmarks/`): the current defaults (faster-whisper / mlx-whisper, Kokoro, BS-Roformer
separation, `atempo` stretching, loudnorm to -16 LUFS) meet every quality target on both machines.
They are kept. The one default with a real cost problem is **separation on CPU** (580 s for 20 s
on a 4-core runner); it stays on by default because it preserves the original soundtrack, and
`--no-separation` is the documented escape hatch. Revisit with a lighter model.

## Consequences
No new dependencies. The benchmark harness (`scripts/bench_dub.py`) is where a Parakeet or
whisper.cpp comparison would be measured first, on the same generated clip plus a few real
recordings kept outside the repository.

## Sources
Research on 2026-12-11: NVIDIA's Parakeet-tdt-0.6b-v3 model card on Hugging Face; Open ASR
Leaderboard figures quoted by third parties; the mac-whisper-speedtest project; Falconsai's
nsfw_image_detection model card.
