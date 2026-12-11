# syntax=docker/dockerfile:1
# CPU image: REST API + CLI with ffmpeg. Models are downloaded on first use into /data.

FROM python:3.13-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_CONSTRAINT=""
WORKDIR /app
# dependencies first so source edits do not invalidate the layer
COPY pyproject.toml uv.lock README.md LICENSE.txt ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project --no-editable
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

FROM python:3.13-slim-bookworm AS runtime
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg rubberband-cli \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 scenshop \
    && mkdir /data && chown scenshop /data
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    SCENSHOP_DATA_DIR=/data
USER scenshop
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/v1/health', timeout=4)"]
# Binding 0.0.0.0 needs an API key: pass -e SCENSHOP_API__API_KEY=... (the server refuses otherwise).
ENTRYPOINT ["scenshop"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8765"]
