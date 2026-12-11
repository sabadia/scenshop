"""Editing a finished job's translation and rendering again from it."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from scenshop.adapters.fakes import FakeProviders
from scenshop.adapters.fakes.providers import FakeTranslator
from scenshop.domain.editing import LineEdit
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import OutputSelection
from scenshop.domain.stage_outputs import SynthesizeOutput, TranslateOutput
from scenshop.domain.stages import Stage
from scenshop.engine.pipeline import PipelineEngine
from scenshop.engine.workspace import Workspace
from scenshop.services.transcript import apply_edits, read_transcript
from tests.engine.helpers import ListSink, make_ctx

DUB = OutputSelection(dub_audio=True, subtitles=True)
LATE = {"subtitles", "synthesize", "fit", "mix"}


def render(tmp_path: Path, *, fakes: FakeProviders | None = None) -> tuple[ListSink, Path]:
    sink = ListSink()
    ctx = make_ctx(tmp_path, sink=sink, fakes=fakes, outputs=DUB, auto_confirm=True)
    PipelineEngine().run(ctx)
    return sink, tmp_path / "work"


def resumed(sink: ListSink) -> set[str]:
    return {
        e.stage.value for e in sink.of("stage_progress") if e.message == "resumed from checkpoint"
    }


def test_lines_pair_the_original_with_the_translation_in_time_order(tmp_path: Path) -> None:
    _, work = render(tmp_path)
    transcript = read_transcript(work, "en")
    assert transcript.target_lang == "en"
    starts = [line.start for line in transcript.lines]
    assert starts == sorted(starts)
    first = transcript.lines[0]
    assert first.source_text == "line 0"
    assert first.text == "[en] line 0"
    assert not first.edited


def test_an_edit_is_used_by_the_next_render_and_nothing_before_the_translation_reruns(
    tmp_path: Path,
) -> None:
    _, work = render(tmp_path)
    before = (tmp_path / "out" / "clip.en.srt").read_text()
    assert "Hello there" not in before

    assert apply_edits(work, [LineEdit(unit_id=0, text="Hello   there\n friend")]) == 1
    sink, _ = render(tmp_path)

    assert {"separate", "transcribe", "segment", "translate"} <= resumed(sink)
    assert not (resumed(sink) & LATE)  # all rendering ran again
    assert "Hello there friend" in (tmp_path / "out" / "clip.en.srt").read_text()
    line = read_transcript(work, "en").lines[0]
    assert line.edited
    assert line.text == "Hello there friend"  # whitespace normalised to one clean line
    report = (tmp_path / "out" / "clip.report.json").read_text()
    assert "Hello there" not in report  # reports never carry text


def test_an_edited_line_is_synthesized_again_with_its_new_length(tmp_path: Path) -> None:
    _, work = render(tmp_path)
    ctx = make_ctx(tmp_path, outputs=DUB, auto_confirm=True)
    PipelineEngine().run(ctx)
    old = {c.unit_id: c.duration_s for c in ctx.out(Stage.SYNTHESIZE, SynthesizeOutput).clips}
    apply_edits(work, [LineEdit(unit_id=0, text="x" * 30)])
    ctx2 = make_ctx(tmp_path, outputs=DUB, auto_confirm=True)
    PipelineEngine().run(ctx2)
    new = {c.unit_id: c.duration_s for c in ctx2.out(Stage.SYNTHESIZE, SynthesizeOutput).clips}
    assert new[0] != old[0]
    assert new[1] == old[1]  # untouched lines render the same


def test_editing_a_refused_line_makes_it_dubbable_again(tmp_path: Path) -> None:
    fakes = FakeProviders(translator=FakeTranslator(refuse_ids=frozenset({1})))
    _, work = render(tmp_path, fakes=fakes)
    assert next(line for line in read_transcript(work, "en").lines if line.unit_id == 1).refused
    apply_edits(work, [LineEdit(unit_id=1, text="A new line")])
    line = next(line for line in read_transcript(work, "en").lines if line.unit_id == 1)
    assert not line.refused
    assert line.edited
    ctx = make_ctx(tmp_path, fakes=fakes, outputs=DUB, auto_confirm=True)
    PipelineEngine().run(ctx)
    assert 1 in [c.unit_id for c in ctx.out(Stage.SYNTHESIZE, SynthesizeOutput).clips]


def test_saving_the_same_text_changes_nothing_and_keeps_the_render(tmp_path: Path) -> None:
    _, work = render(tmp_path)
    assert apply_edits(work, [LineEdit(unit_id=0, text="[en] line 0")]) == 0
    sink, _ = render(tmp_path)
    assert resumed(sink) >= LATE  # everything came from checkpoints


def test_bad_edits_are_rejected_before_anything_is_written(tmp_path: Path) -> None:
    _, work = render(tmp_path)
    before = Workspace(work).peek(Stage.TRANSLATE, TranslateOutput)
    with pytest.raises(ScenshopError) as unknown:
        apply_edits(work, [LineEdit(unit_id=0, text="ok"), LineEdit(unit_id=999, text="x")])
    assert unknown.value.code is ErrorCode.INVALID_REQUEST
    with pytest.raises(ScenshopError) as blank:
        apply_edits(work, [LineEdit(unit_id=0, text=" \n ")])
    assert blank.value.code is ErrorCode.INVALID_REQUEST
    assert Workspace(work).peek(Stage.TRANSLATE, TranslateOutput) == before
    with pytest.raises(ValidationError):
        LineEdit(unit_id=0, text="")
    with pytest.raises(ValidationError):
        LineEdit(unit_id=0, text="x" * 2001)


def test_a_job_without_a_translation_cannot_be_read_or_edited(tmp_path: Path) -> None:
    for missing in (tmp_path / "nothing", tmp_path):
        with pytest.raises(ScenshopError) as exc:
            read_transcript(missing, "en")
        assert exc.value.code is ErrorCode.JOB_STATE_CONFLICT
        with pytest.raises(ScenshopError):
            apply_edits(missing, [LineEdit(unit_id=0, text="x")])
