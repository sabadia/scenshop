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
