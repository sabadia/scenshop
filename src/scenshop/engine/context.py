"""Runtime context handed to every stage."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar
from uuid import UUID

from scenshop.domain.events import StageProgress
from scenshop.domain.jobs import ContentRating, CostLine, DubRequest
from scenshop.domain.stage_outputs import StageOutput
from scenshop.domain.stages import Stage
from scenshop.engine.cancel import CancelToken
from scenshop.ports import ConfirmationGate, EventSink
from scenshop.ports.providers import Providers

T = TypeVar("T", bound=StageOutput)

_MIN_EMIT_INTERVAL_S = 0.25
_MIN_EMIT_DELTA = 0.01


@dataclass
class StageContext:
    job_id: UUID
    request: DubRequest
    media_path: Path
    workdir: Path
    outdir: Path
    providers: Providers
    sink: EventSink
    gate: ConfirmationGate
    cancel: CancelToken
    outputs: dict[Stage, StageOutput] = field(default_factory=dict)
    cost_lines: list[CostLine] = field(default_factory=list)
    notes: dict[str, Any] = field(default_factory=dict)  # free-form, metadata only, for report.json
    audit_dir: Path | None = None  # where the consent audit log lives (defaults to the work dir)
    cleanups: list[Callable[[], None]] = field(default_factory=list)  # run when the job ends
    # set by the engine for the stage currently running
    _stage: Stage | None = None
    _stage_index: int = 0
    _stage_count: int = 1
    _overall_base: float = 0.0
    _overall_span: float = 0.0
    _last_emit_t: float = 0.0
    _last_emit_p: float = -1.0

    @property
    def rating(self) -> ContentRating:
        return self.request.content_rating

    def out(self, stage: Stage, output_type: type[T]) -> T:
        output = self.outputs[stage]
        if not isinstance(output, output_type):  # pragma: no cover - programming error
            msg = f"{stage.value} produced {type(output).__name__}"
            raise TypeError(msg)
        return output

    def has(self, stage: Stage) -> bool:
        return stage in self.outputs

    def work(self, *parts: str) -> Path:
        path = self.workdir.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def progress(self, fraction: float, message: str | None = None) -> None:
        """Report progress of the current stage; also the cooperative cancel point."""
        self.cancel.raise_if_cancelled()
        fraction = min(max(fraction, 0.0), 1.0)
        now = time.monotonic()
        if fraction < 1.0 and (
            now - self._last_emit_t < _MIN_EMIT_INTERVAL_S
            or abs(fraction - self._last_emit_p) < _MIN_EMIT_DELTA
        ):
            return
        self._emit_progress(fraction, message)

    def _emit_progress(self, fraction: float, message: str | None) -> None:
        if self._stage is None:  # pragma: no cover - engine always sets it
            return
        self._last_emit_t = time.monotonic()
        self._last_emit_p = fraction
        self.sink.emit(
            StageProgress(
                job_id=self.job_id,
                stage=self._stage,
                stage_index=self._stage_index,
                stage_count=self._stage_count,
                progress=fraction,
                overall=min(self._overall_base + self._overall_span * fraction, 1.0),
                message=message,
            )
        )
