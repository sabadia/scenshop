#!/usr/bin/env bash
# Build the standalone onedir bundle from a clean, throw-away environment (no heavy ML extras).
#   packaging/build_bundle.sh [output-dir]
# The bundle holds the CLI, the REST API, ffmpeg handling and the cloud providers. Local models are
# not included: they are downloaded on first use, and the heavy Python packages for local speech
# recognition, synthesis and separation are only in the pip and Docker installs (see the README).
set -euo pipefail
out="${1:-dist-bundle}"
here="$(cd "$(dirname "$0")/.." && pwd)"
uv run --isolated --no-project --python 3.13 --with "$here" --with pyinstaller \
  pyinstaller --noconfirm --clean --onedir --name scenshop \
  --distpath "$out" --workpath "$here/build/pyinstaller" --specpath "$here/build/pyinstaller" \
  --collect-submodules scenshop --collect-data scenshop --copy-metadata scenshop \
  --collect-submodules uvicorn --collect-data logfire --collect-submodules pydantic_ai \
  "$here/packaging/launcher.py"
