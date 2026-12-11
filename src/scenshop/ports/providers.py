"""The set of concrete provider instances a job runs with."""

from dataclasses import dataclass

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.ports.audio import Separator, Synthesizer, TimeStretcher
from scenshop.ports.media import MediaToolkit
from scenshop.ports.speech import Diarizer, SpeechToText
from scenshop.ports.translate import Translator


@dataclass
class Providers:
    """The concrete provider instances a job will use. Optional ones may be ``None``."""

    toolkit: MediaToolkit
    stt: SpeechToText | None = None
    diarizer: Diarizer | None = None
    separator: Separator | None = None
    translator: Translator | None = None
    synthesizer: Synthesizer | None = None
    stretcher: TimeStretcher | None = None

    def need[P](self, provider: P | None, what: str) -> P:
        if provider is None:
            msg = f"no {what} provider available"
            raise ScenshopError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        return provider
