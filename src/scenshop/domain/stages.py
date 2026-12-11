"""Pipeline stages in execution order."""

from enum import StrEnum


class Stage(StrEnum):
    PROBE = "probe"
    EXTRACT_AUDIO = "extract_audio"
    DETECT_LANGUAGE = "detect_language"
    SEPARATE = "separate"
    TRANSCRIBE = "transcribe"
    DIARIZE = "diarize"
    SEGMENT = "segment"
    TRANSLATE = "translate"
    SUBTITLES = "subtitles"
    SYNTHESIZE = "synthesize"
    FIT = "fit"
    MIX = "mix"
    MUX = "mux"


STAGE_ORDER: tuple[Stage, ...] = tuple(Stage)
