"""Composition root: builds long-lived collaborators from settings, lazily."""

from functools import cached_property

from scenshop.config.settings import Settings
from scenshop.domain.hardware import HardwareProfile
from scenshop.hardware.probe import probe_hardware
from scenshop.ports.media import MediaToolkit
from scenshop.services.registry import load_provider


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
