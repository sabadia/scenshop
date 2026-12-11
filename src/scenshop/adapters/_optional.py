"""Lazy import of optional heavy libraries with an install hint."""

import importlib
from types import ModuleType

from scenshop.domain.errors import ErrorCode, ProviderError


def import_optional(module: str, install: str) -> ModuleType:
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        missing = getattr(exc, "name", None)
        if missing and missing != module and not module.startswith(f"{missing}."):
            # the package is there but one of its own imports is not
            msg = f"'{module}' needs '{missing}', which is not installed; try: {install}"
        else:
            msg = f"'{module}' is not installed; install it with: {install}"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE) from exc


def prepare_onnxruntime() -> None:
    """Let ONNX Runtime find the CUDA and cuDNN libraries that PyTorch's wheels ship in the venv.

    ``onnxruntime-gpu`` looks for them on the system library path, where only an older CUDA lives
    in the container image, so without this it silently falls back to the CPU. Harmless on a CPU
    build and on machines without a GPU. Call it before the first ONNX session is created.
    """
    try:
        runtime = importlib.import_module("onnxruntime")
        preload = getattr(runtime, "preload_dlls", None)
        if preload is not None and "CUDAExecutionProvider" in runtime.get_available_providers():
            preload()
    except Exception:  # an optional speed-up must never fail a job
        return
