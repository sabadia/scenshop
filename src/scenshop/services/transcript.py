"""Read and edit a finished job's translation, and prepare it for a re-render.

Edits are written into the job's translate checkpoint, and every later checkpoint is dropped, so
the next run redoes only subtitles, synthesis, fitting, mixing and muxing. Nothing before the
translation (probing, separation, recognition, diarization, language detection) runs again.
Text never goes to logs: errors name unit ids and counts only.
"""

from collections.abc import Iterable
from pathlib import Path

from scenshop.domain.editing import EditableLine, EditableTranscript, LineEdit
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.stage_outputs import SegmentOutput, TranslateOutput
from scenshop.domain.stages import STAGE_ORDER, Stage
from scenshop.engine.workspace import Workspace

DOWNSTREAM: tuple[Stage, ...] = STAGE_ORDER[STAGE_ORDER.index(Stage.TRANSLATE) + 1 :]


def _conflict(message: str) -> ScenshopError:
    return ScenshopError(message, code=ErrorCode.JOB_STATE_CONFLICT)


def _stored(work: Path) -> tuple[Workspace, SegmentOutput, TranslateOutput]:
    if not work.is_dir():
        raise _conflict("the job has no working files (it was deleted or never started)")
    workspace = Workspace(work)
    segments = workspace.peek(Stage.SEGMENT, SegmentOutput)
    translation = workspace.peek(Stage.TRANSLATE, TranslateOutput)
    if segments is None or translation is None:
        raise _conflict("the job has no translation yet")
    return workspace, segments, translation


def read_transcript(work: Path, target_lang: str) -> EditableTranscript:
    _, segments, translation = _stored(work)
    by_unit = {t.unit_id: t for t in translation.units}
    lines = [
        EditableLine(
            unit_id=u.id,
            start=u.start,
            end=u.end,
            speaker=u.speaker,
            source_text=u.text,
            text=by_unit[u.id].text,
            refused=by_unit[u.id].refused,
            edited=by_unit[u.id].edited,
        )
        for u in sorted(segments.units, key=lambda u: u.start)
        if u.id in by_unit
    ]
    return EditableTranscript(target_lang=target_lang, lines=lines)


def apply_edits(work: Path, edits: Iterable[LineEdit]) -> int:
    """Store the new texts and invalidate everything rendered from them. Returns lines changed."""
    workspace, _, translation = _stored(work)
    wanted: dict[int, str] = {}
    for edit in edits:
        text = " ".join(edit.text.split())  # one clean line: no stray newlines or padding
        if not text:
            msg = f"line {edit.unit_id} is empty"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        wanted[edit.unit_id] = text
    known = {t.unit_id for t in translation.units}
    unknown = sorted(set(wanted) - known)
    if unknown:
        msg = f"unknown line ids: {', '.join(map(str, unknown))}"
        raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
    changed = 0
    units = []
    for unit in translation.units:
        new = wanted.get(unit.unit_id)
        if new is not None and (new != unit.text or unit.refused):
            unit = unit.model_copy(update={"text": new, "edited": True, "refused": False})
            changed += 1
        units.append(unit)
    if changed:
        workspace.replace(Stage.TRANSLATE, translation.model_copy(update={"units": units}))
        invalidate_downstream(work)
    return changed


def invalidate_downstream(work: Path) -> None:
    """Drop every checkpoint after the translation so the next run renders again."""
    workspace = Workspace(work)
    for stage in DOWNSTREAM:
        workspace.invalidate(stage)
