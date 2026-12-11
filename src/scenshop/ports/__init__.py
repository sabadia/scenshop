"""typing.Protocol interfaces implemented by adapters."""

from scenshop.ports.audio import Separator, Synthesizer, TimeStretcher
from scenshop.ports.media import MediaToolkit
from scenshop.ports.runtime import ConfirmationGate, EventSink
from scenshop.ports.speech import Diarizer, ProgressFn, SpeechToText
from scenshop.ports.translate import Translator

__all__ = [
    "ConfirmationGate",
    "Diarizer",
    "EventSink",
    "MediaToolkit",
    "ProgressFn",
    "Separator",
    "SpeechToText",
    "Synthesizer",
    "TimeStretcher",
    "Translator",
]
