from itertools import pairwise
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from scenshop.domain.dubbing import DubUnit, FitStrategy, SynthClip
from scenshop.domain.transcript import Segment, Transcript
from scenshop.engine.fitting import (
    MAX_DRIFT_S,
    MAX_SPEEDUP,
    FitDeps,
    fit_unit,
)
from scenshop.engine.rates import char_budget, chars_per_second
from scenshop.engine.segmentation import MAX_BORROW_S, segment_transcript
from scenshop.engine.stages.audio_stages import assign_voices
from scenshop.engine.subtitles import build_cues, format_srt, format_vtt, wrap_text


def unit(start: float = 0.0, end: float = 2.0, budget_end: float = 2.5) -> DubUnit:
    return DubUnit(id=0, start=start, end=end, budget_end=budget_end, text="x")


def clip(duration: float) -> SynthClip:
    return SynthClip(unit_id=0, path=Path("c.wav"), duration_s=duration, voice="v", provider="p")


def deps(cps: float = 10.0) -> FitDeps:
    """Synthesis duration proportional to text length; retranslation truncates the text."""
    return FitDeps(
        synthesize=lambda text: clip(len(text) / cps),
        retranslate=lambda text, cap: text[:cap],
        stretch=lambda path, ratio: path.with_suffix(".fit.wav"),
    )


# ---- fitting ---------------------------------------------------------------


def test_clip_shorter_than_unit_needs_nothing() -> None:
    out = fit_unit(unit(), "x" * 10, clip(1.0), deps())
    assert out.result.strategy is FitStrategy.NONE
    assert out.clip is not None
    assert out.result.drift_s == 0


def test_clip_that_fits_in_the_borrowed_gap() -> None:
    out = fit_unit(unit(), "x" * 24, clip(2.4), deps())
    assert out.result.strategy is FitStrategy.BORROW_GAP


def test_small_overflow_is_stretched() -> None:
    out = fit_unit(unit(), "x" * 28, clip(2.8), deps())  # budget 2.5, overflow 12%
    assert out.result.strategy is FitStrategy.STRETCH
    assert 1 / MAX_SPEEDUP <= out.result.stretch_ratio < 1
    assert out.clip is not None
    assert out.clip.duration_s <= 2.5 + 1e-6


def test_big_overflow_retranslates_shorter_first() -> None:
    long_text = "x" * 60  # 6s at 10 cps vs a 2.5 s budget
    out = fit_unit(unit(), long_text, clip(6.0), deps())
    assert out.result.attempts > 1
    assert len(out.text) < len(long_text)
    assert out.result.strategy is FitStrategy.RETRANSLATE


def test_hopeless_overflow_keeps_original_audio() -> None:
    stubborn = FitDeps(
        synthesize=lambda text: clip(10.0),
        retranslate=lambda text, cap: text,
        stretch=lambda path, ratio: path,
    )
    out = fit_unit(unit(), "x" * 100, clip(10.0), stubborn)
    assert out.clip is None
    assert out.result.strategy is FitStrategy.KEEP_ORIGINAL


@given(
    duration=st.floats(min_value=0.1, max_value=30, allow_nan=False),
    length=st.integers(min_value=5, max_value=400),
    window=st.floats(min_value=0.5, max_value=8, allow_nan=False),
    gap=st.floats(min_value=0, max_value=2, allow_nan=False),
)
def test_fit_invariants(duration: float, length: int, window: float, gap: float) -> None:
    u = unit(0.0, window, window + gap)
    out = fit_unit(u, "x" * length, clip(duration), deps())
    r = out.result
    # speech is never sped up beyond the cap, and drift is bounded unless audio is kept
    assert r.stretch_ratio >= 1 / MAX_SPEEDUP - 1e-9
    assert r.stretch_ratio <= 1.0
    if out.clip is None:
        assert r.strategy is FitStrategy.KEEP_ORIGINAL
    else:
        assert r.drift_s <= MAX_DRIFT_S + 1e-9
        assert out.clip.duration_s <= u.budget + MAX_DRIFT_S + 1e-6
    assert 1 <= r.attempts <= 3


# ---- segmentation ----------------------------------------------------------


def seg(i: int, start: float, end: float, text: str = "t", speaker: str | None = None) -> Segment:
    return Segment(id=i, start=start, end=end, text=text, speaker=speaker)


def test_segmentation_borrows_gap_but_not_into_next_unit() -> None:
    units = segment_transcript(
        Transcript(language="ja", segments=[seg(0, 0, 2), seg(1, 2.5, 4), seg(2, 10, 12)])
    )
    assert [u.id for u in units] == [0, 1, 2]
    assert units[0].budget_end < 2.5  # stops before the next unit starts
    assert units[1].budget_end == 4 + MAX_BORROW_S  # long silence is capped
    assert units[2].budget_end == 12 + MAX_BORROW_S


def test_segmentation_drops_empty_segments_and_keeps_speakers() -> None:
    units = segment_transcript(
        Transcript(language="ja", segments=[seg(0, 0, 1, "  "), seg(1, 1, 2, " hi ", "S1")])
    )
    assert len(units) == 1
    assert (units[0].text, units[0].speaker, units[0].id) == ("hi", "S1", 0)


# ---- rates -----------------------------------------------------------------


def test_char_budget_scales_with_duration_and_language() -> None:
    assert char_budget(4, "en") > char_budget(2, "en") > 0
    assert char_budget(4, "zh") < char_budget(4, "en")  # CJK is denser
    assert char_budget(0.01, "en") >= 4
    assert chars_per_second("xx") > 0


# ---- subtitles -------------------------------------------------------------


def test_wrap_text_limits_and_cjk() -> None:
    lines = wrap_text("word " * 30)
    assert all(len(line) <= 42 for line in lines)
    cjk = wrap_text("あ" * 100)
    assert [len(c) for c in cjk] == [42, 42, 16]
    assert wrap_text("   ") == []


def test_cues_have_min_duration_never_overlap_and_split_long_text() -> None:
    cues = build_cues([(0.0, 0.2, "short"), (1.0, 6.0, "word " * 40), (6.0, 7.0, "end")])
    assert cues[0].end - cues[0].start >= 0.1
    for a, b in pairwise(cues):
        assert a.end <= b.start + 1e-9
    assert all(len(c.lines) <= 2 for c in cues)
    assert len(cues) > 3  # the long item became several cues


def test_srt_and_vtt_format() -> None:
    cues = build_cues([(3661.5, 3663.0, "hello")])
    assert format_srt(cues) == "1\n01:01:01,500 --> 01:01:03,000\nhello\n"
    assert format_vtt(cues) == "WEBVTT\n\n01:01:01.500 --> 01:01:03.000\nhello\n"
    assert format_srt([]) == ""
    assert format_vtt([]) == "WEBVTT\n\n"


# ---- voices ----------------------------------------------------------------


def test_assign_voices_cycles_and_honours_forced_voice() -> None:
    assert assign_voices(["A", "B", "A", "C"], ["v1", "v2"], None) == {
        "A": "v1", "B": "v2", "C": "v1",
    }  # fmt: skip
    assert assign_voices([None], ["v1"], None) == {"speaker": "v1"}
    assert assign_voices(["A", "B"], ["v1"], "forced") == {"A": "forced", "B": "forced"}
    assert assign_voices(["A"], [], None) == {}


# ---- fitting a whole timeline ----------------------------------------------


@st.composite
def timelines(draw: st.DrawFn) -> list[tuple[DubUnit, int]]:
    """Consecutive speech segments with random gaps, and a translated text length for each."""
    t, segments, lengths = 0.0, [], []
    for i in range(draw(st.integers(1, 8))):
        start = t + draw(st.floats(0.0, 3.0))
        end = start + draw(st.floats(0.3, 6.0))
        segments.append(seg(i, start, end))
        lengths.append(draw(st.integers(3, 200)))
        t = end
    units = segment_transcript(Transcript(language="ja", segments=segments))
    return list(zip(units, lengths, strict=True))


@given(timelines(), st.floats(min_value=5.0, max_value=25.0))
def test_fitted_clips_never_overlap_the_next_unit(
    case: list[tuple[DubUnit, int]], cps: float
) -> None:
    starts = {a.id: b.start for (a, _), (b, _) in pairwise(case)}  # what FitStage passes
    fitted: list[tuple[DubUnit, SynthClip]] = []
    for u, length in case:
        text = "x" * length
        c = clip(len(text) / cps).model_copy(update={"unit_id": u.id})
        slack = max(starts.get(u.id, float("inf")) - u.budget_end, 0.0)
        out = fit_unit(u, text, c, deps(cps), max_drift=slack)
        if out.clip is not None:
            fitted.append((u, out.clip))
    for (a, a_clip), (b, _) in pairwise(fitted):
        assert a.start + a_clip.duration_s <= b.start + 1e-6, (a, a_clip.duration_s, b)


def test_tolerated_drift_never_exceeds_the_free_time_before_the_next_unit() -> None:
    u = unit(0.0, 2.0, 2.0)  # no borrowable gap: the next unit starts right at 2.0
    out = fit_unit(u, "x" * 23, clip(2.3), deps(), max_drift=0.0)  # a stretch to 2.0 still fits
    assert out.clip is not None
    assert out.clip.duration_s <= 2.0 + 1e-6
    hopeless = fit_unit(u, "x" * 30, clip(3.0), deps(), max_drift=0.0)  # 3.0/1.18 = 2.54 > 2.0
    assert hopeless.result.strategy in {FitStrategy.RETRANSLATE, FitStrategy.KEEP_ORIGINAL}
    if hopeless.clip is not None:
        assert hopeless.clip.duration_s <= 2.0 + 1e-6
