# Benchmark: ci-ubuntu-cpu

Run 2026-12-11 with scenshop 0.3.0
(Linux x86_64, 4 CPUs, accelerators: cpu).
Whisper model `small`, Kokoro TTS, BS-Roformer separation, `atempo` stretching.
A 20 s generated clip, English to Spanish, scripted translation (audio quality and
speed only).

| Metric | Value | Target |
|---|---|---|
| Sync drift p95 | 0 ms | < 150 ms |
| Sync drift max | 0 ms | |
| Dub loudness | -16.0 LUFS | -16 +/- 1 |
| Background kept (chord share before speech) | 99.9% | > 20% |
| Dub round-trip WER (Whisper vs script) | 30.8% | informational |
| Source WER through separation | 0.0% | informational |
| Units kept as original audio | 0 | 0 |
| Wall time | 594.3 s | |
| Real-time factor | 29.72x | lower is faster |

Fit strategies: {"none": 1, "borrow_gap": 1}

| Stage | Seconds |
|---|---|
| probe | 0.0 |
| extract_audio | 0.1 |
| detect_language | 6.7 |
| separate | 580.1 |
| transcribe | 2.4 |
| segment | 0.0 |
| translate | 0.0 |
| synthesize | 2.4 |
| fit | 0.0 |
| mix | 2.0 |
| mux | 0.6 |
