"""Providers that keep model files on disk expose them for the model manager."""

from typing import Protocol, runtime_checkable

from scenshop.domain.models import ModelInfo
from scenshop.ports.speech import ProgressFn


@runtime_checkable
class ModelManaged(Protocol):
    name: str

    def models(self) -> list[ModelInfo]:
        """Every model file this provider needs, installed or not. Never downloads."""
        ...

    def pull(self, progress: ProgressFn) -> list[ModelInfo]:
        """Download (and verify) whatever is missing; return the resulting state."""
        ...

    def remove(self) -> int:
        """Delete the managed model files; return the bytes freed."""
        ...
