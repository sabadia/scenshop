"""Opt-in voice cloning for a dub job: consent log, reference selection, voice lifecycle.

Cloning is never the default. It needs explicit consent, it is refused for adult-rated jobs
(ADR 0006), and every voice it creates is deleted when the job ends. The audit log records that
consent was given and which opaque voice ids were created and removed. It never contains audio,
transcript text, file names or speaker names.
"""

import json
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.policy import ensure_cloning_allowed
from scenshop.domain.stage_outputs import ExtractOutput, SegmentOutput, SeparateOutput
from scenshop.domain.stages import Stage
from scenshop.engine.context import StageContext
from scenshop.ports.audio import Synthesizer, VoiceCloning
from scenshop.speech.reference import Span, extract_references

log = logging.getLogger(__name__)

AUDIT_FILE = "cloning-audit.jsonl"


class ConsentLog:
    """Append-only JSON Lines file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def record(self, event: str, **fields: str | int | bool) -> None:
        entry = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), "event": event, **fields}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, sort_keys=True) + "\n"
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line.encode())
            os.fsync(fd)
        finally:
            os.close(fd)


def audit_log(ctx: StageContext) -> ConsentLog:
    return ConsentLog((ctx.audit_dir or ctx.workdir) / AUDIT_FILE)


def clone_speaker_voices(
    ctx: StageContext, synth: Synthesizer, voices: dict[str, str]
) -> dict[str, str]:
    """Replace stock voices by cloned ones for every speaker with a usable reference clip.

    Speakers without enough clean solo speech keep their stock voice. Every created voice is
    scheduled for deletion on ``ctx.cleanups``.
    """
    ensure_cloning_allowed(ctx.request)  # again here: this is the last line of defence
    if not isinstance(synth, VoiceCloning):
        msg = f"provider '{synth.name}' cannot clone voices"
        raise ScenshopError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
    units = ctx.out(Stage.SEGMENT, SegmentOutput).units
    diarized = any(u.speaker is not None for u in units)
    spans = [Span(u.start, u.end, u.speaker if diarized else "speaker") for u in units]
    if ctx.has(Stage.SEPARATE):
        source = ctx.out(Stage.SEPARATE, SeparateOutput).vocals
    else:  # no stem: the reference may carry music and effects, so quality will suffer
        source = ctx.out(Stage.EXTRACT_AUDIO, ExtractOutput).asr_wav
        ctx.notes["cloning_reference_unseparated"] = True
    references = extract_references(source, spans, ctx.work("references"))

    audit = audit_log(ctx)
    job = str(ctx.job_id)
    audit.record(
        "consent_recorded", job_id=job, provider=synth.name, speakers=len(references), consent=True
    )
    cloned: dict[str, str] = {}
    short = 0
    for speaker, (path, ref) in references.items():
        voice_id = synth.clone_voice(path, name=f"scenshop-{uuid.uuid4().hex[:12]}")
        audit.record("voice_created", job_id=job, provider=synth.name, voice_id=voice_id)
        ctx.cleanups.append(_deleter(ctx, synth, voice_id))
        cloned[speaker] = voice_id
        short += ref.short
    ctx.notes["cloning"] = {
        "provider": synth.name,
        "speakers_cloned": len(cloned),
        "speakers_stock": len(voices) - len(set(cloned) & set(voices)),
        "short_references": short,
    }
    return {**voices, **{s: v for s, v in cloned.items() if s in voices}}


def _deleter(ctx: StageContext, synth: VoiceCloning, voice_id: str):  # type: ignore[no-untyped-def]
    def delete() -> None:
        audit = audit_log(ctx)
        try:
            synth.delete_voice(voice_id)
        except ProviderError:
            # keep the id so the operator can remove it by hand
            audit.record("voice_delete_failed", job_id=str(ctx.job_id), voice_id=voice_id)
            log.warning("could not delete a cloned voice; see the cloning audit log")
            return
        audit.record("voice_deleted", job_id=str(ctx.job_id), voice_id=voice_id)

    return delete
