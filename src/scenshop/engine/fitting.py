"""Fit a synthesized clip into its time slot: retranslate shorter, stretch, borrow silence.

Pure decision logic with injected effects so it can be property-tested without audio.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from scenshop.domain.dubbing import DubUnit, FitResult, FitStrategy, SynthClip

MAX_SPEEDUP = 1.18  # never speed speech up by more than 18%
MAX_RETRIES = 2
MAX_DRIFT_S = 0.6  # tolerated overflow after everything else; beyond it keep original audio
EPSILON = 0.02


@dataclass
class FitDeps:
    synthesize: Callable[[str], SynthClip]  # text -> clip
    retranslate: Callable[[str, int], str]  # (current text, max_chars) -> shorter text
    stretch: Callable[[Path, float], Path]  # (clip path, ratio<1 shortens) -> new path


@dataclass
class FitOutcome:
    clip: SynthClip | None  # None when the original audio is kept
    result: FitResult
    text: str


def fit_unit(
    unit: DubUnit,
    text: str,
    clip: SynthClip,
    deps: FitDeps,
    *,
    max_drift: float = MAX_DRIFT_S,
) -> FitOutcome:
    """Fit ``clip`` into ``unit``'s slot.

    ``max_drift`` caps how far past the budget a clip may run. Callers pass the free time before
    the next unit starts, so a tolerated overflow can never talk over the next line.
    """
    max_drift = min(max_drift, MAX_DRIFT_S)
    budget = unit.budget
    attempts = 1
    current = clip

    def shorter_cap(c: SynthClip) -> int:
        ratio = budget / max(c.duration_s, EPSILON)
        return max(4, int(len(text) * ratio * 0.95))

    # 1. shorten the text while the overflow is too large to hide with a gentle speed-up
    while current.duration_s > budget * MAX_SPEEDUP and attempts <= MAX_RETRIES:
        text = deps.retranslate(text, shorter_cap(current))
        current = deps.synthesize(text)
        attempts += 1

    duration = current.duration_s
    if duration <= unit.duration + EPSILON:
        return FitOutcome(current, _result(unit, FitStrategy.NONE, 1.0, current, attempts), text)
    if duration <= budget:
        strategy = FitStrategy.BORROW_GAP
        return FitOutcome(current, _result(unit, strategy, 1.0, current, attempts), text)

    # 2. speed up within the cap
    ratio = max(budget / duration, 1 / MAX_SPEEDUP)
    stretched_duration = duration * ratio
    drift = stretched_duration - budget
    if drift > max_drift + 1e-9:
        result = FitResult(
            unit_id=unit.id,
            strategy=FitStrategy.KEEP_ORIGINAL,
            drift_s=0.0,
            attempts=attempts,
        )
        return FitOutcome(None, result, text)
    new_path = deps.stretch(current.path, ratio)
    fitted = current.model_copy(update={"path": new_path, "duration_s": stretched_duration})
    strategy = FitStrategy.RETRANSLATE if attempts > 1 else FitStrategy.STRETCH
    result = FitResult(
        unit_id=unit.id,
        strategy=strategy,
        stretch_ratio=ratio,
        drift_s=max(drift, 0.0),
        attempts=attempts,
    )
    return FitOutcome(fitted, result, text)


def _result(
    unit: DubUnit, strategy: FitStrategy, ratio: float, clip: SynthClip, attempts: int
) -> FitResult:
    drift = max(clip.duration_s - unit.budget, 0.0)
    if attempts > 1 and strategy in {FitStrategy.NONE, FitStrategy.BORROW_GAP}:
        strategy = FitStrategy.RETRANSLATE
    return FitResult(
        unit_id=unit.id,
        strategy=strategy,
        stretch_ratio=ratio,
        drift_s=drift,
        attempts=attempts,
    )
