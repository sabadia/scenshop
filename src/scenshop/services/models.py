"""List, download and delete the local model files that providers keep on disk."""

from collections.abc import Callable

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.models import ModelInfo
from scenshop.ports.models import ModelManaged
from scenshop.ports.speech import ProgressFn
from scenshop.services.registry import load_provider

# providers whose weights live on disk and can be managed here
MANAGED_PROVIDERS = ("faster-whisper", "kokoro", "audio-separator")

Loader = Callable[[str], Callable[..., object]]


class ModelManager:
    def __init__(
        self, settings: Settings, hardware: HardwareProfile, loader: Loader = load_provider
    ) -> None:
        self._settings = settings
        self._hardware = hardware
        self._load = loader

    def _provider(self, name: str) -> ModelManaged:
        if name not in MANAGED_PROVIDERS:
            known = ", ".join(MANAGED_PROVIDERS)
            msg = f"unknown model provider '{name}' (choose one of: {known})"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        provider = self._load(name)(settings=self._settings, hardware=self._hardware)
        if not isinstance(provider, ModelManaged):  # pragma: no cover - guarded by the tuple
            msg = f"'{name}' does not manage model files"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        return provider

    def installed_and_missing(self) -> list[ModelInfo]:
        """Every managed model, installed or not. Providers whose extra is missing are skipped."""
        out: list[ModelInfo] = []
        for name in MANAGED_PROVIDERS:
            try:
                out.extend(self._provider(name).models())
            except ScenshopError:
                continue  # extra not installed: nothing to list
        return out

    def pull(self, name: str, progress: ProgressFn) -> list[ModelInfo]:
        return self._provider(name).pull(progress)

    def remove(self, name: str) -> int:
        return self._provider(name).remove()
