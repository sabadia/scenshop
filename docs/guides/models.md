# Models

The local providers use model files that are not part of the Python package. Scenshop downloads them
on first use, or ahead of time with `scenshop models pull`, so a first job is not slowed down and an
offline machine can be prepared in advance.

```sh
scenshop models ls                 # what is on disk and what is missing
scenshop models pull kokoro        # download and verify
scenshop models rm kokoro --yes    # delete what Scenshop downloaded
```

`models ls --json` gives the same list for scripts. A provider whose Python extra is not installed is
not listed, because there is nothing to manage.

## What is managed

| Name | Used by | Download | Where it goes |
|---|---|---|---|
| `kokoro` | the `kokoro` voices | `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the kokoro-onnx release, about 350 MB, **size and SHA-256 are checked** | `<data dir>/models/kokoro`, or `SCENSHOP_KOKORO_MODEL_DIR` |
| `faster-whisper` | local speech recognition on CPU and CUDA | the Whisper model chosen for your hardware, from Hugging Face | `<data dir>/models/whisper` |
| `audio-separator` | vocal/background separation | the BS-Roformer model file | `<data dir>/models/separation` |

Not managed here, because they are fetched by their own libraries or are gated: the pyannote
diarization pipeline (needs your accepted `HF_TOKEN`, see the [dubbing guide](dubbing.md#speakers)),
mlx-whisper on Apple silicon, WhisperX alignment models and MADLAD-400. They download
themselves into the Hugging Face cache on first use.

## Offline machines

1. On a machine with network access, run `scenshop models pull ...` for what you need.
2. Copy `<data dir>/models` to the offline machine (same layout), or point `SCENSHOP_DATA_DIR` at it.
3. Run with `--profile local` so nothing tries to reach a cloud provider.

For Kokoro you can also put your own copy of the two files in a folder and set
`SCENSHOP_KOKORO_MODEL_DIR`. Files you supplied are never deleted by `models rm`.

## Choosing the Whisper model

faster-whisper uses `large-v3-turbo` when an NVIDIA GPU is present and `small` otherwise, to keep CPU runs
practical. WhisperX and mlx-whisper default to `large-v3-turbo`. Override the size with
`SCENSHOP_STT_MODEL` (for example `large-v3-turbo`, `medium`, `small`, `base`). `scenshop doctor` prints
what a job would use.

## Disk space

Plan for a few GB for a full local setup (Whisper, separation and Kokoro). The CUDA
Docker image is large (about 19 GB) because it carries PyTorch and the CUDA libraries; keep models on a
volume so they are not downloaded again for every container, see the [Docker and GPU guide](docker-gpu.md).
