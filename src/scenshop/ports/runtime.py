"""Ports for runtime plumbing: event sink and the language confirmation gate."""

from typing import Protocol

from scenshop.domain.events import ProgressEvent
from scenshop.domain.jobs import CostEstimate
from scenshop.domain.language import LanguageCode, LanguageDetection


class EventSink(Protocol):
    def emit(self, event: ProgressEvent) -> None: ...


class ConfirmationGate(Protocol):
    def confirm(self, detection: LanguageDetection, cost: CostEstimate) -> LanguageCode:
        """Block until the user confirms (or overrides) the detected language.

        Raises ``CancelledError`` if the job is cancelled while waiting.
        """
        ...
