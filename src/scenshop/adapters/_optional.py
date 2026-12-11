"""Lazy import of optional heavy libraries with an install hint."""

import importlib
from types import ModuleType

from scenshop.domain.errors import ErrorCode, ProviderError


def import_optional(module: str, install: str) -> ModuleType:
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        msg = f"'{module}' is not installed; install it with: {install}"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE) from exc
