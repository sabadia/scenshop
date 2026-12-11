"""Translation and subtitle output."""

import json
from pathlib import Path
from typing import Any

from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.events import ArtifactReady
from scenshop.domain.jobs import Artifact, ArtifactKind, SubtitleFormat
from scenshop.domain.stage_outputs import (
    DetectOutput,
    SegmentOutput,
    StageOutput,
    SubtitlesOutput,
    TranslateOutput,
)
from scenshop.domain.stages import Stage
from scenshop.engine.context import StageContext
from scenshop.engine.rates import char_budget
from scenshop.engine.stage import PipelineStage
from scenshop.engine.subtitles import build_cues, format_srt, format_vtt
from scenshop.ports.translate import UsageReporting

_MIME = {SubtitleFormat.SRT: "application/x-subrip", SubtitleFormat.VTT: "text/vtt"}


def output_stem(ctx: StageContext) -> str:
    return ctx.media_path.stem


def make_artifact(
    ctx: StageContext, *, id_: str, kind: ArtifactKind, path: Path, mime: str, language: str | None
) -> Artifact:
    return Artifact(
        id=id_,
        kind=kind,
        filename=path.name,
        path=path,
        mime_type=mime,
        language=language,
        size_bytes=path.stat().st_size,
    )


class TranslateStage(PipelineStage):
    name = Stage.TRANSLATE
    output_type = TranslateOutput
    weight = 6.0

    def cache_key(self, ctx: StageContext) -> str:
        r = ctx.request
        tr = ctx.providers.translator.name if ctx.providers.translator else ""
        glossary = json.dumps(r.glossary, sort_keys=True)
        return f"{tr}|{r.target_lang}|{r.outputs.dub_audio}|{r.content_rating}|{glossary}"

    def run(self, ctx: StageContext) -> StageOutput:
        translator = ctx.providers.need(ctx.providers.translator, "translation")
        units = ctx.out(Stage.SEGMENT, SegmentOutput).units
        source = ctx.out(Stage.DETECT_LANGUAGE, DetectOutput).source_lang
        target = ctx.request.target_lang
        budgets = (
            {u.id: char_budget(u.budget, target) for u in units}
            if ctx.request.outputs.dub_audio
            else None
        )
        translated = translator.translate(
            units,
            source=source,
            target=target,
            rating=ctx.rating,
            max_chars=budgets,
            progress=ctx.progress,
            glossary=ctx.request.glossary or None,
        )
        if [t.unit_id for t in translated] != [u.id for u in units]:
            msg = "translator returned a different set of units than it was given"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        ctx.progress(1.0)
        summary: dict[str, Any] = {
            "provider": translator.name,
            "units": len(translated),
            "refused_units": sum(t.refused for t in translated),
        }
        if isinstance(translator, UsageReporting):
            usage = translator.usage()
            summary["usage"] = [u.model_dump(mode="json") for u in usage]
            known = all(u.cost_usd is not None for u in usage)
            # unknown prices (e.g. a custom gateway model) are reported as null, never as free
            summary["cost_usd"] = round(sum(u.cost_usd or 0.0 for u in usage), 6) if known else None
        summary.update(getattr(translator, "notes", {}))
        ctx.notes["translation"] = summary  # metadata only: never any text
        return TranslateOutput(units=translated)


class SubtitlesStage(PipelineStage):
    name = Stage.SUBTITLES
    output_type = SubtitlesOutput
    weight = 1.0

    def cache_key(self, ctx: StageContext) -> str:
        formats = ",".join(sorted(f.value for f in ctx.request.subtitle_formats))
        return f"{formats}|source={ctx.request.source_subtitles}"

    def run(self, ctx: StageContext) -> StageOutput:
        units = ctx.out(Stage.SEGMENT, SegmentOutput).units
        translated = {t.unit_id: t for t in ctx.out(Stage.TRANSLATE, TranslateOutput).units}
        # a refused unit keeps its original wording rather than being dropped or reworded
        target_items = [
            (u.start, u.end, u.text if translated[u.id].refused else translated[u.id].text)
            for u in units
        ]
        tracks = [(ctx.request.target_lang, target_items)]
        if ctx.request.source_subtitles:
            source = ctx.out(Stage.DETECT_LANGUAGE, DetectOutput).source_lang
            tracks.append((source, [(u.start, u.end, u.text) for u in units]))
        artifacts: list[Artifact] = []
        for language, items in tracks:
            cues = build_cues(items)
            for fmt in ctx.request.subtitle_formats:
                path = ctx.outdir / f"{output_stem(ctx)}.{language}.{fmt.value}"
                body = format_srt(cues) if fmt is SubtitleFormat.SRT else format_vtt(cues)
                path.write_text(body, encoding="utf-8")
                artifacts.append(
                    make_artifact(
                        ctx,
                        id_=f"subtitles-{language}-{fmt.value}",
                        kind=ArtifactKind.SUBTITLES,
                        path=path,
                        mime=_MIME[fmt],
                        language=language,
                    )
                )
        ctx.progress(1.0)
        return SubtitlesOutput(artifacts=artifacts, files=[a.path for a in artifacts])


def emit_artifacts(ctx: StageContext, artifacts: list[Artifact]) -> None:
    for artifact in artifacts:
        ctx.sink.emit(ArtifactReady(job_id=ctx.job_id, artifact=artifact))


def write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
