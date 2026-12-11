# Install

Scenshop needs Python 3.12 or newer and `ffmpeg` on the path (the Docker image has both).

## From PyPI

```sh
uv tool install "scenshop[local-stt,local-tts,separation,diarization]"   # or: pipx install ...
scenshop doctor
```

Drop the extras you do not need. With no extras you get the CLI, the REST API and the cloud providers.

## From source with uv

```sh
git clone https://github.com/sabadia/scenshop && cd scenshop
uv sync                       # core, CLI and API
uv run scenshop --version
uv run scenshop doctor        # what hardware and tools were found
```

Heavy features are optional extras, so a small install stays small:

| Extra | Adds |
|---|---|
| `local-stt` | faster-whisper speech recognition (CPU and CUDA). WhisperX is used instead if you also install the `whisperx` package, which is in no extra |
| `mlx` | mlx-whisper on Apple silicon |
| `local-mt` | local machine translation (CTranslate2, MADLAD) |
| `local-tts` | Kokoro text to speech |
| `separation` | vocal and background separation (BS-Roformer) |
| `diarization` | speaker detection with pyannote (needs a Hugging Face token) |

```sh
uv sync --extra local-stt --extra local-tts --extra separation
scenshop models pull kokoro        # download model files ahead of time
```

!!! tip "PyPI"
    Released versions are published to PyPI through Trusted Publishing, so
    `pip install scenshop` (or `uv tool install scenshop`) installs the same wheel that is attached
    to the GitHub release. Add the extras you need, for example `scenshop[local-stt,local-tts]`.

## Docker

```sh
docker run -p 8765:8765 -v scenshop-data:/data \
  -e SCENSHOP_API__API_KEY=change-me ghcr.io/sabadia/scenshop:latest
```

Tags: `<version>` and `latest` (CPU, amd64 and arm64), `<version>-cuda` and `cuda` (NVIDIA GPUs,
amd64, needs a recent driver and the NVIDIA container toolkit). Images run as a non-root user, keep
data in `/data`, and are signed with cosign and attested.

## Standalone bundle

Each GitHub Release has `scenshop-<version>-<platform>.zip` for Linux x64, macOS arm64 and Windows
x64: unzip and run `scenshop`. A bundle holds the CLI, the REST API and the cloud providers. It does
not hold the heavy local-model packages, so use pip or Docker for local dubbing. Bundles are not code
signed; on macOS clear the quarantine flag with `xattr -dr com.apple.quarantine scenshop`.

## Verify a download

Releases include `SHA256SUMS` and build provenance. Check a file with `sha256sum -c SHA256SUMS` and
`gh attestation verify <file> --repo sabadia/scenshop`.
