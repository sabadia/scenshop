"""Composition root: builds long-lived collaborators from settings, lazily."""

from functools import cached_property

from scenshop.config.settings import Settings
from scenshop.domain.hardware import HardwareProfile
from scenshop.hardware.probe import probe_hardware
from scenshop.ports.media import MediaToolkit
from scenshop.services.job_manager import JobManager
from scenshop.services.registry import load_provider
from scenshop.services.stores.sqlite import SqliteJobStore


class Container:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @cached_property
    def hardware(self) -> HardwareProfile:
        return probe_hardware()

    @cached_property
    def media_toolkit(self) -> MediaToolkit:
        caps = self.hardware.ffmpeg
        factory = load_provider("ffmpeg")
        return factory(ffmpeg=caps.path or "ffmpeg", ffprobe=caps.ffprobe_path or "ffprobe")

    @cached_property
    def store(self) -> SqliteJobStore:
        self.settings.ensure_dirs()
        return SqliteJobStore(self.settings.db_path)

    @cached_property
    def job_manager(self) -> JobManager:
        return JobManager(self.settings, self.store)

    def close(self) -> None:
        if "job_manager" in self.__dict__:
            self.job_manager.shutdown()
        if "store" in self.__dict__:
            self.store.close()
