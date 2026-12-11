"""Cooperative cancellation shared by the engine, stages and the worker control thread."""

import threading

from scenshop.domain.errors import CancelledError


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def is_set(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            msg = "job cancelled"
            raise CancelledError(msg)
