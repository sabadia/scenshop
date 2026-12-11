import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

from scenshop.adapters.fakes import FakeProviders, build_fake_providers
from scenshop.adapters.fakes.wav import write_silence
from scenshop.domain.errors import CancelledError
from scenshop.domain.events import ProgressEvent
from scenshop.domain.jobs import DubRequest, OutputSelection
from scenshop.domain.language import LanguageCode, LanguageDetection
from scenshop.engine.cancel import CancelToken
from scenshop.engine.context import StageContext
from scenshop.ports.providers import Providers


class ListSink:
    def __init__(self) -> None:
        self.events: list[ProgressEvent] = []
        self._lock = threading.Lock()

    def emit(self, event: ProgressEvent) -> None:
        with self._lock:
            self.events.append(event)

    def of(self, type_: str) -> list:  # type: ignore[type-arg]
        return [e for e in self.events if e.type == type_]


class FixedGate:
    def __init__(self, answer: LanguageCode | None = None, cancel: CancelToken | None = None):
        self.answer = answer
        self.calls: list[LanguageDetection] = []
        self.cancel = cancel

    def confirm(self, detection: LanguageDetection, cost: object) -> LanguageCode:
        self.calls.append(detection)
        if self.cancel and self.cancel.is_set():
            raise CancelledError("cancelled")
        return self.answer or detection.language


def make_ctx(
    tmp_path: Path,
    *,
    outputs: OutputSelection | None = None,
    providers: Providers | None = None,
    fakes: FakeProviders | None = None,
    seconds: float = 12.0,
    gate: FixedGate | None = None,
    sink: ListSink | None = None,
    cancel: CancelToken | None = None,
    **request_kw: Any,
) -> StageContext:
    media = tmp_path / "in" / "clip.wav"
    if not media.exists():
        write_silence(media, seconds)
    request = DubRequest(
        input_path=media,
        outputs=outputs or OutputSelection(subtitles=True),
        target_lang="en",
        **request_kw,
    )
    return StageContext(
        job_id=uuid4(),
        request=request,
        media_path=media,
        workdir=tmp_path / "work",
        outdir=tmp_path / "out",
        providers=providers or build_fake_providers(fakes),
        sink=sink or ListSink(),
        gate=gate or FixedGate(),
        cancel=cancel or CancelToken(),
    )
