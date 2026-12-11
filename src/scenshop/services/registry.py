"""Lazy adapter loading through the ``scenshop.providers`` entry-point group.

Adapters are looked up by name at runtime, so the CLI and API never import
vendor code (or heavy ML libraries) until a provider is actually used.
"""

from importlib.metadata import entry_points
from typing import Any

from scenshop.domain.errors import ErrorCode, ScenshopError

GROUP = "scenshop.providers"


def load_provider(name: str) -> Any:
    for ep in entry_points(group=GROUP):
        if ep.name == name:
            return ep.load()
    msg = f"provider adapter '{name}' is not installed (entry point group {GROUP})"
    raise ScenshopError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
