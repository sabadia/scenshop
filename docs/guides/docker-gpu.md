# Docker, GPU and Podman

Two images are published to GitHub Container Registry for every release. Both are signed with cosign
(keyless) and carry an SBOM and build provenance.

| Tag | Platforms | Contains | Use it for |
|---|---|---|---|
| `ghcr.io/sabadia/scenshop:<version>`, `:latest` | amd64, arm64 | the API and CLI with the **cloud** providers (Groq, ElevenLabs, Anthropic, Google, OpenAI-compatible), ffmpeg, Rubber Band | a small server that calls cloud APIs; no local models |
| `ghcr.io/sabadia/scenshop:<version>-cuda`, `:cuda` | amd64 | everything above plus the **local stack**: Whisper, Kokoro, separation, diarization, on CUDA | an NVIDIA GPU machine running everything locally |

Both run as a non-root user (uid 10001), keep all data in the `/data` volume, listen on port 8765 and have
a health check on `/v1/health`. The default command is `scenshop serve --host 0.0.0.0 --port 8765`, so any
other `scenshop` command works as arguments.

## CPU image

```sh
docker run -d --name scenshop -p 8765:8765 -v scenshop-data:/data \
  -e SCENSHOP_API__API_KEY="$(openssl rand -hex 32)" \
  -e GROQ_API_KEY -e ELEVENLABS_API_KEY \
  ghcr.io/sabadia/scenshop:latest
```

A key is **required** because the server listens on all interfaces inside the container. Name each key
variable without a value to pass it from your shell, so it never appears in your command history.

## CUDA image

Requirements on the host: an NVIDIA GPU, a recent driver (**580 or newer**, because the bundled PyTorch uses
CUDA 13) and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/).

```sh
docker run -d --name scenshop --gpus all -p 8765:8765 -v scenshop-data:/data \
  -e SCENSHOP_API__API_KEY="$(openssl rand -hex 32)" \
  ghcr.io/sabadia/scenshop:cuda
```

Check that the GPU is used:

```sh
docker exec scenshop scenshop doctor
docker exec scenshop python -c "import onnxruntime as o; o.preload_dlls(); print(o.get_available_providers())"
```

The images use faster-whisper for recognition (WhisperX is used instead when you install the `whisperx`
package into the environment). The second line should include `CUDAExecutionProvider`. In 1.0.1 `TensorrtExecutionProvider` is listed first;
it is not installed, so ONNX Runtime logs an `EP Error` once per session and falls back to CUDA, which is
harmless (tracked in issue 147). Speech recognition and speaker detection run through PyTorch or
CTranslate2 on the GPU; Kokoro and any ONNX-format separation model run through ONNX Runtime, which the CUDA image installs in its GPU build (1.0.1 and
newer; earlier CUDA images silently ran those two on the CPU).

The image is large (about 19 GB) because it carries PyTorch and the CUDA libraries. Pull it once and keep
models on the volume so they are fetched once:

```sh
docker exec scenshop scenshop models pull kokoro
docker exec scenshop scenshop models pull audio-separator
```

## Running a job in a container

The server is the normal way, with the API. For a one-off CLI job, mount the folder holding your file and
make sure the container user can write to the output folder:

```sh
mkdir -p out && chmod 777 out        # the container runs as uid 10001
docker run --rm --gpus all -v scenshop-data:/data -v "$PWD:/work" -w /work \
  -e GROQ_API_KEY ghcr.io/sabadia/scenshop:cuda \
  dub talk.mp4 --audio --to es --yes -o /work/out
```

## Compose

```yaml
services:
  scenshop:
    image: ghcr.io/sabadia/scenshop:cuda
    ports: ["127.0.0.1:8765:8765"]      # publish on loopback only; put a reverse proxy in front
    environment:
      SCENSHOP_API__API_KEY: ${SCENSHOP_API_KEY:?set a key}
      SCENSHOP_RETENTION__DAYS: "7"
      GROQ_API_KEY:
    volumes: ["scenshop-data:/data"]
    deploy:
      resources:
        reservations:
          devices: [{driver: nvidia, count: all, capabilities: [gpu]}]
    restart: unless-stopped
volumes:
  scenshop-data:
```

## Podman

Podman works with the same images. The CPU image needs nothing special. For the GPU, generate a CDI
specification once and request the device:

```sh
sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
podman run -d --name scenshop --device nvidia.com/gpu=all -p 8765:8765 -v scenshop-data:/data \
  -e SCENSHOP_API__API_KEY ghcr.io/sabadia/scenshop:cuda
```

On SELinux hosts add `:Z` to bind mounts (`-v "$PWD:/work:Z"`). Rootless Podman maps uid 10001 into your
user namespace, so for bind mounts use `--userns=keep-id:uid=10001,gid=10001` or a named volume.

## Disk space

Images and build cache add up fast. Docker keeps layers under `/var/lib/docker` (or `/var/lib/containerd`);
if `docker` starts failing with `no space left on device`, free space first (`docker system df`,
`docker image prune -a`, `docker builder prune`) before touching anything else. A machine that also builds
the CUDA image locally needs about 50 GB free.

## Building locally

```sh
docker build -t scenshop:cpu .
docker build -f Dockerfile.cuda -t scenshop:cuda .
```

The CUDA build swaps the CPU-only `onnxruntime` for `onnxruntime-gpu` of the same version and fails if the
CUDA provider is not available afterwards, so a broken image cannot be published.
