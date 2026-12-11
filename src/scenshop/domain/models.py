"""Local model files that providers download and keep on disk."""

from pathlib import Path

from pydantic import BaseModel


class ModelInfo(BaseModel):
    provider: str  # the provider that uses it, e.g. "kokoro"
    name: str  # a file or model identifier, e.g. "kokoro-v1.0.onnx" or "small"
    path: Path
    installed: bool
    size_bytes: int = 0  # on disk when installed, else the expected download size (0 = unknown)
    managed: bool = True  # False for files the user supplied; they are never deleted
    license: str = ""
