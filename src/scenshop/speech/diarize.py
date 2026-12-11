"""Attach speaker labels to a transcript from diarization turns (pure, no ML imports).

A Whisper segment can span a change of speaker. Splitting it at word boundaries keeps every
dub unit speaker-pure, so each speaker is re-voiced with their own voice.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from scenshop.domain.transcript import Segment, Speaker, Transcript, Word

NO_SPACE_LANGUAGES = frozenset({"ja", "zh", "th", "lo", "km", "my"})
NEAREST_TURN_S = 0.5  # a word outside every turn joins the nearest one if this close
MIN_RUN_WORDS = 2  # a speaker run this short and brief is diarization jitter, not a speaker
MIN_RUN_S = 0.5


@dataclass(frozen=True)
class Turn:
    start: float
    end: float
    speaker: str


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def speaker_at(turns: Sequence[Turn], start: float, end: float) -> str | None:
    """Speaker with the most overlap; else the nearest turn within ``NEAREST_TURN_S``."""
    best: dict[str, float] = {}
    for t in turns:
        got = _overlap(start, end, t.start, t.end)
        if got > 0:
            best[t.speaker] = best.get(t.speaker, 0.0) + got
    if best:
        return max(best, key=lambda s: best[s])
    mid = (start + end) / 2
    near = min(turns, key=lambda t: min(abs(mid - t.start), abs(mid - t.end)), default=None)
    if near is not None and min(abs(mid - near.start), abs(mid - near.end)) <= NEAREST_TURN_S:
        return near.speaker
    return None


def _runs(words: list[Word], labels: list[str | None]) -> list[tuple[str | None, list[Word]]]:
    runs: list[tuple[str | None, list[Word]]] = []
    for word, label in zip(words, labels, strict=True):
        if runs and runs[-1][0] == label:
            runs[-1][1].append(word)
        else:
            runs.append((label, [word]))
    return runs


def _absorb_jitter(
    runs: list[tuple[str | None, list[Word]]],
) -> list[tuple[str | None, list[Word]]]:
    """Merge tiny runs into their neighbour so one stray word does not become a speaker change."""
    changed = True
    while changed and len(runs) > 1:
        changed = False
        for i, (_label, words) in enumerate(runs):
            brief = len(words) <= MIN_RUN_WORDS and words[-1].end - words[0].start < MIN_RUN_S
            if not brief:
                continue
            target = i - 1 if i > 0 else i + 1
            runs[target] = (runs[target][0], sorted(runs[target][1] + words, key=lambda w: w.start))
            del runs[i]
            changed = True
            break
    merged: list[tuple[str | None, list[Word]]] = []
    for label, words in runs:
        if merged and merged[-1][0] == label:
            merged[-1][1].extend(words)
        else:
            merged.append((label, list(words)))
    return merged


def _join(words: list[Word], language: str) -> str:
    sep = "" if language in NO_SPACE_LANGUAGES else " "
    return sep.join(w.text.strip() for w in words).strip()


def assign_speakers(transcript: Transcript, turns: Sequence[Turn]) -> Transcript:
    """Return a copy of ``transcript`` with a speaker on every segment (split where needed)."""
    ordered = sorted(turns, key=lambda t: t.start)
    out: list[Segment] = []
    for seg in transcript.segments:
        if len(seg.words) < 2:  # nothing to split on: label the whole segment
            out.append(seg.model_copy(update={"speaker": speaker_at(ordered, seg.start, seg.end)}))
            continue
        labels = [speaker_at(ordered, w.start, w.end) for w in seg.words]
        runs = _absorb_jitter(_runs(seg.words, labels))
        if len(runs) == 1:
            out.append(seg.model_copy(update={"speaker": runs[0][0]}))
            continue
        for label, words in runs:
            out.append(
                seg.model_copy(
                    update={
                        "speaker": label,
                        "words": words,
                        "start": words[0].start,
                        "end": words[-1].end,
                        "text": _join(words, transcript.language),
                    }
                )
            )
    segments = [s.model_copy(update={"id": i}) for i, s in enumerate(out)]
    totals: dict[str, float] = {}
    for s in segments:
        if s.speaker:
            totals[s.speaker] = totals.get(s.speaker, 0.0) + s.duration
    speakers = [
        Speaker(id=spk, total_speech_s=round(total, 3))
        for spk, total in sorted(totals.items(), key=lambda kv: -kv[1])
    ]
    return transcript.model_copy(update={"segments": segments, "speakers": speakers})
