"""Dubbing intermediate models: dub units, translations, synthesized clips, fit results."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

NonNegative = Annotated[float, Field(ge=0.0)]


class DubUnit(BaseModel):
    """A sentence-like chunk of speech that is translated and re-voiced as one piece."""

    id: int
    start: NonNegative
    end: NonNegative
    budget_end: NonNegative  # end plus the usable silence before the next unit
    text: str
    speaker: str | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not (self.start <= self.end <= self.budget_end):
            msg = "require start <= end <= budget_end"
            raise ValueError(msg)
        return self

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def budget(self) -> float:
        return self.budget_end - self.start


class TranslatedUnit(BaseModel):
    unit_id: int
    text: str
    max_chars: Annotated[int, Field(gt=0)] | None = None
    attempts: Annotated[int, Field(ge=1)] = 1
    refused: bool = False  # provider refused; original audio is kept for this unit
    edited: bool = False  # the text was set by a person, not the translator


class SynthClip(BaseModel):
    unit_id: int
    path: Path
    duration_s: NonNegative
    voice: str
    provider: str


class FitStrategy(StrEnum):
    NONE = "none"  # already fit
    PAD = "pad"
    STRETCH = "stretch"
    RETRANSLATE = "retranslate"
    BORROW_GAP = "borrow_gap"
    KEEP_ORIGINAL = "keep_original"


class FitResult(BaseModel):
    unit_id: int
    strategy: FitStrategy
    stretch_ratio: Annotated[float, Field(gt=0.0)] = 1.0
    drift_s: float = 0.0  # signed: positive = clip ends after the unit's budget
    attempts: Annotated[int, Field(ge=1)] = 1
