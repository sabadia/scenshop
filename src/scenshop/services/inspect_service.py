"""Media inspection use case."""

import tempfile
from pathlib import Path

from pydantic import BaseModel

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.language import LanguageDetection
from scenshop.domain.media import MediaInfo
from scenshop.engine.language import detect_language
from scenshop.ports.media import MediaToolkit
from scenshop.ports.speech import SpeechToText


class InspectResult(BaseModel):
    media: MediaInfo
    detection: LanguageDetection | None = None  # present when language detection was requested


class InspectService:
    def __init__(self, toolkit: MediaToolkit) -> None:
        self.toolkit = toolkit

    def inspect(self, path: Path, *, stt: SpeechToText | None = None) -> InspectResult:
        """Probe ``path``; with ``stt`` also identify the spoken language."""
        media = self.toolkit.probe(path)
        if stt is None:
            return InspectResult(media=media)
        primary = media.primary_audio
        if primary is None:
            msg = "the file has no audio stream to analyse"
            raise ScenshopError(msg, code=ErrorCode.NO_AUDIO_STREAM)
        with tempfile.TemporaryDirectory(prefix="scenshop-detect-") as tmp:
            work = Path(tmp)
            wav = self.toolkit.extract_audio(path, work / "asr.wav", stream_index=primary.index)
            detection = detect_language(stt, wav, work / "clips")
        return InspectResult(media=media, detection=detection)
