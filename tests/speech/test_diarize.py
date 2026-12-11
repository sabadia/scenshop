"""Speaker assignment: examples for the rules, hypothesis for the invariants."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scenshop.domain.transcript import Segment, Transcript, Word
from scenshop.speech.diarize import Turn, assign_speakers, speaker_at


def words(*spec: tuple[str, float, float]) -> list[Word]:
    return [Word(text=t, start=s, end=e) for t, s, e in spec]


def transcript(*segments: Segment, language: str = "en") -> Transcript:
    return Transcript(language=language, segments=list(segments))


def seg(i: int, ws: list[Word], text: str | None = None) -> Segment:
    return Segment(
        id=i, start=ws[0].start, end=ws[-1].end, text=text or " ".join(w.text for w in ws), words=ws
    )


A, B = "SPEAKER_00", "SPEAKER_01"


def test_speaker_at_prefers_overlap_then_nearest_within_half_a_second() -> None:
    turns = [Turn(0, 2, A), Turn(2, 5, B)]
    assert speaker_at(turns, 1.8, 3.0) == B  # 0.2 s with A, 1.0 s with B
    assert speaker_at(turns, 5.3, 5.6) == B  # just after the last turn
    assert speaker_at(turns, 9.0, 9.5) is None  # nowhere near any turn
    assert speaker_at([], 0, 1) is None


def test_a_single_speaker_keeps_the_segment_whole() -> None:
    ws = words(("Hello", 0.0, 0.4), ("there", 0.5, 0.9))
    out = assign_speakers(transcript(seg(0, ws)), [Turn(0, 1, A)])
    assert [(s.speaker, s.text) for s in out.segments] == [(A, "Hello there")]
    assert [(sp.id, sp.total_speech_s) for sp in out.speakers] == [(A, 0.9)]


def test_a_segment_spanning_two_speakers_is_split_at_the_word_boundary() -> None:
    ws = words(("Hi", 0.0, 0.4), ("Anna", 0.5, 1.0), ("hello", 1.6, 2.0), ("Bob", 2.1, 2.6))
    out = assign_speakers(transcript(seg(0, ws)), [Turn(0, 1.3, A), Turn(1.4, 3, B)])
    assert [(s.id, s.speaker, s.text) for s in out.segments] == [
        (0, A, "Hi Anna"),
        (1, B, "hello Bob"),
    ]
    assert out.segments[1].start == 1.6
    assert out.segments[1].end == 2.6
    assert [(sp.id, sp.total_speech_s) for sp in out.speakers] == [(A, 1.0), (B, 1.0)]


def test_a_stray_word_does_not_create_a_speaker_change() -> None:
    ws = words(
        ("one", 0.0, 0.4),
        ("two", 0.5, 0.9),
        ("uh", 1.0, 1.2),
        ("three", 1.3, 1.8),
        ("four", 1.9, 2.4),
    )
    turns = [Turn(0, 0.95, A), Turn(0.95, 1.25, B), Turn(1.25, 3, A)]  # B only owns "uh"
    out = assign_speakers(transcript(seg(0, ws)), turns)
    assert [(s.speaker, s.text) for s in out.segments] == [(A, "one two uh three four")]


def test_languages_written_without_spaces_are_joined_without_them() -> None:
    ws = words(("こんにちは", 0.0, 1.0), ("元気", 1.1, 2.0), ("です", 2.1, 3.0), ("か", 3.1, 4.0))
    out = assign_speakers(
        transcript(seg(0, ws), language="ja"), [Turn(0, 2.05, A), Turn(2.05, 5, B)]
    )
    assert [s.text for s in out.segments] == ["こんにちは元気", "ですか"]


def test_segments_without_words_are_labelled_by_overlap() -> None:
    s = Segment(id=0, start=1.0, end=3.0, text="no word timings")
    out = assign_speakers(transcript(s), [Turn(0, 1.5, A), Turn(1.5, 4, B)])
    assert out.segments[0].speaker == B  # 1.5 s vs 0.5 s


def test_unmatched_speech_gets_no_speaker_instead_of_a_guess() -> None:
    out = assign_speakers(
        transcript(seg(0, words(("far", 50.0, 50.4), ("away", 50.5, 50.9)))), [Turn(0, 1, A)]
    )
    assert out.segments[0].speaker is None
    assert out.speakers == []


def test_original_transcript_is_not_mutated() -> None:
    original = transcript(seg(0, words(("a", 0, 1), ("b", 1.2, 2))))
    assign_speakers(original, [Turn(0, 5, A)])
    assert original.segments[0].speaker is None


# ---- invariants ------------------------------------------------------------------------------


@st.composite
def scenario(draw: st.DrawFn) -> tuple[Transcript, list[Turn]]:
    t = 0.0
    segments: list[Segment] = []
    for i in range(draw(st.integers(1, 4))):
        ws: list[Word] = []
        for n in range(draw(st.integers(1, 8))):
            start = t + draw(st.floats(0.0, 0.6))
            end = start + draw(st.floats(0.05, 0.6))
            ws.append(Word(text=f"w{i}_{n}", start=start, end=end))
            t = end
        segments.append(seg(i, ws))
    turns: list[Turn] = []
    cursor = 0.0
    while cursor < t + 1:
        length = draw(st.floats(0.1, 3.0))
        turns.append(Turn(cursor, cursor + length, draw(st.sampled_from([A, B, "SPEAKER_02"]))))
        cursor += length
    return transcript(*segments), turns


@given(scenario())
def test_no_word_is_ever_lost_duplicated_or_reordered(case: tuple[Transcript, list[Turn]]) -> None:
    original, turns = case
    out = assign_speakers(original, turns)
    before = [w.text for s in original.segments for w in s.words]
    after = [w.text for s in out.segments for w in s.words]
    assert after == before
    assert [s.id for s in out.segments] == list(range(len(out.segments)))
    for s in out.segments:
        assert s.start <= s.end
        assert s.words[0].start == s.start
        assert s.words[-1].end == s.end
    starts = [s.start for s in out.segments]
    assert starts == sorted(starts)


@given(scenario())
def test_every_segment_has_one_known_speaker_when_turns_cover_the_audio(
    case: tuple[Transcript, list[Turn]],
) -> None:
    original, turns = case  # the generator covers the whole timeline
    out = assign_speakers(original, turns)
    assert all(s.speaker in {A, B, "SPEAKER_02"} for s in out.segments)
    assert {sp.id for sp in out.speakers} == {s.speaker for s in out.segments}
    assert sum(sp.total_speech_s for sp in out.speakers) == pytest.approx(
        sum(s.duration for s in out.segments), abs=0.01 * max(len(out.segments), 1)
    )
