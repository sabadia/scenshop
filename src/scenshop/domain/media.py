"""Media container metadata."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, computed_field


class StreamKind(StrEnum):
    VIDEO = "video"
    AUDIO = "audio"
    SUBTITLE = "subtitle"
    DATA = "data"


class Stream(BaseModel):
    index: Annotated[int, Field(ge=0)]
    kind: StreamKind
    codec: str | None = None
    language: str | None = None
    title: str | None = None
    duration_s: float | None = None
    default: bool = False
    # audio
    channels: int | None = None
    sample_rate: int | None = None
    # video
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    attached_pic: bool = False  # cover art exposed as a video stream


class MediaInfo(BaseModel):
    path: Path
    container: str
    duration_s: float | None = None
    size_bytes: Annotated[int, Field(ge=0)] = 0
    bit_rate: int | None = None
    streams: list[Stream] = []

    def _of(self, kind: StreamKind) -> list[Stream]:
        return [s for s in self.streams if s.kind == kind]

    @property
    def video_streams(self) -> list[Stream]:
        return self._of(StreamKind.VIDEO)

    @property
    def audio_streams(self) -> list[Stream]:
        return self._of(StreamKind.AUDIO)

    @property
    def subtitle_streams(self) -> list[Stream]:
        return self._of(StreamKind.SUBTITLE)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_video(self) -> bool:
        return any(not s.attached_pic for s in self.video_streams)

    @property
    def primary_audio(self) -> Stream | None:
        audio = self.audio_streams
        if not audio:
            return None
        return next((s for s in audio if s.default), audio[0])
