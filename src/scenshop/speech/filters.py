"""Remove Whisper-style hallucinations on non-speech (music, breaths, moans, silence).

Whisper invents text such as "Thank you for watching" over breathing and noise. Only
statistics and the segment text are inspected here; nothing is logged.
"""

import re
from dataclasses import dataclass

from scenshop.domain.transcript import Segment, Transcript

NO_SPEECH_PROB = 0.6
LOGPROB_FLOOR = -1.0
COMPRESSION_CEILING = 2.4
MIN_WORD_CONFIDENCE = 0.25
MAX_REPEATS = 2

# Typical phantom outputs; only dropped when the statistics also look suspicious.
_PHANTOM = (
    "thank you for watching", "thanks for watching", "please subscribe", "subscribe to",
    "like and subscribe", "see you in the next", "subtitles by", "amara.org",
    "transcribed by", "ご視聴ありがとうございました", "チャンネル登録", "字幕", "请不吝点赞",
    "시청해 주셔서 감사합니다", "구독", "спасибо за просмотр", "продолжение следует",
)  # fmt: skip
_ANNOTATION = re.compile(r"^\s*[\[\(\uff08\u3010][^\]\)\uff09\u3011]{0,40}[\]\)\uff09\u3011]\s*$")
_ONLY_SYMBOLS = re.compile(r"^[\W_♪♫]*$", re.UNICODE)


@dataclass(frozen=True)
class FilterReport:
    kept: int
    dropped: int
    reasons: dict[str, int]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _drop_reason(seg: Segment) -> str | None:
    text = seg.text.strip()
    if not text or _ONLY_SYMBOLS.match(text):
        return "empty"
    if _ANNOTATION.match(text):
        return "annotation"  # "[Music]", "(laughs)": sounds, not dialogue
    nsp, lp = seg.no_speech_prob, seg.avg_logprob
    if nsp is not None and lp is not None and nsp > NO_SPEECH_PROB and lp < LOGPROB_FLOOR:
        return "no_speech"
    if seg.compression_ratio is not None and seg.compression_ratio > COMPRESSION_CEILING:
        return "repetitive"
    suspicious = (nsp is not None and nsp > 0.2) or (lp is not None and lp < -0.8)
    norm = _norm(text)
    if suspicious and any(p in norm for p in _PHANTOM):
        return "phantom_phrase"
    if seg.words:
        confs = [w.confidence for w in seg.words if w.confidence is not None]
        if confs and len(seg.words) <= 3 and sum(confs) / len(confs) < MIN_WORD_CONFIDENCE:
            return "low_confidence"
    return None


def filter_segments(segments: list[Segment]) -> tuple[list[Segment], FilterReport]:
    kept: list[Segment] = []
    reasons: dict[str, int] = {}
    repeats = 0
    previous = ""
    for seg in segments:
        reason = _drop_reason(seg)
        if reason is None:
            norm = _norm(seg.text)
            repeats = repeats + 1 if norm == previous else 0
            previous = norm
            if repeats >= MAX_REPEATS:  # a decoding loop: keep the first occurrences only
                reason = "loop"
        if reason is not None:
            reasons[reason] = reasons.get(reason, 0) + 1
            continue
        kept.append(seg)
    renumbered = [s.model_copy(update={"id": i}) for i, s in enumerate(kept)]
    return renumbered, FilterReport(
        kept=len(kept), dropped=len(segments) - len(kept), reasons=reasons
    )


def filter_transcript(transcript: Transcript) -> tuple[Transcript, FilterReport]:
    segments, report = filter_segments(transcript.segments)
    return transcript.model_copy(update={"segments": segments}), report
