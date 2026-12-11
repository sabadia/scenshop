"""Media inspection use case."""

from pathlib import Path

from pydantic import BaseModel

from scenshop.domain.language import LanguageDetection
from scenshop.domain.media import MediaInfo
from scenshop.ports.media import MediaToolkit


class InspectResult(BaseModel):
    media: MediaInfo
    detection: LanguageDetection | None = None  # filled once language detection lands (M3)


class InspectService:
    def __init__(self, toolkit: MediaToolkit) -> None:
        self.toolkit = toolkit

    def inspect(self, path: Path) -> InspectResult:
        return InspectResult(media=self.toolkit.probe(path))
