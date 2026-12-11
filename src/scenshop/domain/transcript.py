"""Transcription results."""

from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from scenshop.domain.language import LanguageCode

NonNegative = Annotated[float, Field(ge=0.0)]


class Word(BaseModel):
    text: str
    start: NonNegative
    end: NonNegative
    confidence: Annotated[float, Field(ge=0.0, le=1.0)] | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            msg = "word end precedes start"
            raise ValueError(msg)
        return self


class Segment(BaseModel):
    id: int
    start: NonNegative
    end: NonNegative
    text: str
    words: list[Word] = []
    speaker: str | None = None
    avg_logprob: float | None = None
    no_speech_prob: Annotated[float, Field(ge=0.0, le=1.0)] | None = None
    compression_ratio: float | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            msg = "segment end precedes start"
            raise ValueError(msg)
        return self

    @property
    def duration(self) -> float:
        return self.end - self.start


class Speaker(BaseModel):
    id: str
    label: str | None = None
    total_speech_s: NonNegative = 0.0


class Transcript(BaseModel):
    language: LanguageCode
    segments: list[Segment] = []
    speakers: list[Speaker] = []
    provider: str | None = None

    @property
    def text(self) -> str:
        return " ".join(s.text.strip() for s in self.segments)
