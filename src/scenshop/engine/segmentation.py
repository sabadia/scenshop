"""Turn a transcript into dub units (the translation/synthesis granularity)."""

from scenshop.domain.dubbing import DubUnit
from scenshop.domain.transcript import Transcript

MAX_BORROW_S = 2.0  # at most this much silence after a unit may be used by its dub
GAP_GUARD_S = 0.05


def segment_transcript(transcript: Transcript) -> list[DubUnit]:
    """One unit per non-empty segment; each may extend into the silence before the next."""
    segments = [s for s in transcript.segments if s.text.strip()]
    units: list[DubUnit] = []
    for i, seg in enumerate(segments):
        nxt = segments[i + 1].start if i + 1 < len(segments) else None
        budget_end = seg.end + MAX_BORROW_S
        if nxt is not None:
            budget_end = min(budget_end, max(seg.end, nxt - GAP_GUARD_S))
        units.append(
            DubUnit(
                id=len(units),
                start=seg.start,
                end=seg.end,
                budget_end=budget_end,
                text=seg.text.strip(),
                speaker=seg.speaker,
            )
        )
    return units
