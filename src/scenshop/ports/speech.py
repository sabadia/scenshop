"""Ports for speech recognition and speaker diarization."""

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from scenshop.domain.language import LanguageCode, LanguageDetection
from scenshop.domain.transcript import Transcript

ProgressFn = Callable[[float, str | None], None]
"""``(fraction 0..1, message)``; implementations should call it regularly."""


class SpeechToText(Protocol):
    name: str

    def detect_language(self, audio: Path) -> LanguageDetection:
        """Identify the spoken language of one short clip (the engine picks speech-only clips)."""
        ...

    def transcribe(
        self, audio: Path, language: LanguageCode | None, progress: ProgressFn
    ) -> Transcript:
        """Transcribe with word timestamps and per-segment statistics.

        Return raw output (``no_speech_prob``, ``avg_logprob``, ``compression_ratio`` when the
        engine provides them): the engine removes hallucinations centrally.
        """
        ...


class Diarizer(Protocol):
    name: str

    def diarize(self, audio: Path, transcript: Transcript, progress: ProgressFn) -> Transcript:
        """Return ``transcript`` with ``speaker`` set on every segment."""
        ...
