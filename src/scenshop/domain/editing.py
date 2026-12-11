"""Editable view of a finished job's translation."""

from typing import Annotated

from pydantic import BaseModel, Field

from scenshop.domain.language import LanguageCode

MAX_LINE_CHARS = 2000
NonNegative = Annotated[float, Field(ge=0.0)]


class EditableLine(BaseModel):
    unit_id: int
    start: NonNegative
    end: NonNegative
    speaker: str | None = None
    source_text: str
    text: str
    refused: bool = False  # the provider refused this line: the original audio is kept
    edited: bool = False


class LineEdit(BaseModel):
    unit_id: int
    text: Annotated[str, Field(min_length=1, max_length=MAX_LINE_CHARS)]


class EditableTranscript(BaseModel):
    target_lang: LanguageCode
    lines: list[EditableLine]
