# Benchmark: m2-pro-cpu

Run 2026-12-11 with scenshop 0.3.0
(Darwin arm64, 10 CPUs, accelerators: mps, cpu).
Whisper model `small`, Kokoro TTS, BS-Roformer separation, `atempo` stretching.
A 20 s generated clip, English to Spanish, scripted translation (audio quality and
speed only).

| Metric | Value | Target |
|---|---|---|
| Sync drift p95 | 0 ms | < 150 ms |
| Sync drift max | 0 ms | |
| Dub loudness | -16.0 LUFS | -16 +/- 1 |
| Background kept (chord share before speech) | 100.0% | > 20% |
| Dub round-trip WER (Whisper vs script) | 0.0% | informational |
| Source WER through separation | 0.0% | informational |
| Units kept as original audio | 0 | 0 |
| Wall time | 65.4 s | |
| Real-time factor | 3.27x | lower is faster |

Fit strategies: {"none": 1, "borrow_gap": 2}

| Stage | Seconds |
|---|---|
| probe | 0.0 |
| extract_audio | 0.1 |
| detect_language | 22.5 |
| separate | 36.7 |
| transcribe | 1.9 |
| segment | 0.0 |
| translate | 0.0 |
| synthesize | 1.9 |
| fit | 0.0 |
| mix | 2.0 |
| mux | 0.3 |
