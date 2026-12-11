"""The pipeline engine: plans stages, runs them with checkpoints, events and cancellation."""

import logging
import time
from collections import Counter

from scenshop.domain.errors import CancelledError, ErrorCode, ScenshopError
from scenshop.domain.events import ArtifactReady, StateChanged
from scenshop.domain.jobs import Artifact, ArtifactKind, JobState
from scenshop.domain.stage_outputs import (
    DetectOutput,
    FitOutput,
    ProbeOutput,
    StageOutput,
    TranslateOutput,
)
from scenshop.domain.stages import Stage
from scenshop.engine.context import StageContext
from scenshop.engine.planner import plan_rest
from scenshop.engine.stage import PipelineStage
from scenshop.engine.stages.audio_stages import FitStage, MixStage, MuxStage, SynthesizeStage
from scenshop.engine.stages.media_stages import ExtractAudioStage, ProbeStage
from scenshop.engine.stages.speech_stages import (
    DetectLanguageStage,
    DiarizeStage,
    SegmentStage,
    SeparateStage,
    TranscribeStage,
)
from scenshop.engine.stages.text_stages import (
    SubtitlesStage,
    TranslateStage,
    make_artifact,
    output_stem,
    write_json,
)
from scenshop.engine.workspace import Workspace, chain_key, file_fingerprint
from scenshop.observability.tracing import stage_span

log = logging.getLogger(__name__)


def default_stages() -> dict[Stage, PipelineStage]:
    stages: list[PipelineStage] = [
        ProbeStage(),
        ExtractAudioStage(),
        DetectLanguageStage(),
        SeparateStage(),
        TranscribeStage(),
        DiarizeStage(),
        SegmentStage(),
        TranslateStage(),
        SubtitlesStage(),
        SynthesizeStage(),
        FitStage(),
        MixStage(),
        MuxStage(),
    ]
    return {s.name: s for s in stages}


class PipelineEngine:
    def __init__(self, stages: dict[Stage, PipelineStage] | None = None) -> None:
        self.stages = stages or default_stages()

    def run(self, ctx: StageContext) -> list[Artifact]:
        """Run every needed stage and return all artifacts (including ``report.json``)."""
        workspace = Workspace(ctx.workdir)
        ctx.outdir.mkdir(parents=True, exist_ok=True)
        timings: dict[str, float] = {}
        cached: list[str] = []
        key = chain_key(file_fingerprint(ctx.media_path), Stage.PROBE, str(ctx.rating))

        self._run_stage(ctx, workspace, Stage.PROBE, key, 0, 1, 0.0, 0.0, timings, cached)
        media = ctx.out(Stage.PROBE, ProbeOutput).media

        plan = [Stage.EXTRACT_AUDIO, *plan_rest(ctx.request, media, ctx.providers)]
        total = 1 + len(plan)
        weights = [self.stages[s].weight for s in plan]
        scale = sum(weights) or 1.0
        base = 0.0
        key = chain_key(key, Stage.PROBE, "")
        try:
            for index, stage in enumerate(plan, start=1):
                span = self.stages[stage].weight / scale
                key = self._run_stage(
                    ctx, workspace, stage, key, index, total, base, span, timings, cached
                )
                base += span
        finally:
            self._cleanup(ctx)  # also on failure and cancellation

        artifacts = self._collect(ctx)
        report = self._write_report(ctx, timings, cached, artifacts)
        artifacts.append(report)
        ctx.sink.emit(ArtifactReady(job_id=ctx.job_id, artifact=report))
        return artifacts

    @staticmethod
    def _cleanup(ctx: StageContext) -> None:
        while ctx.cleanups:
            action = ctx.cleanups.pop()
            try:
                action()
            except Exception as exc:  # never let cleanup hide the real outcome
                log.warning("cleanup failed (%s)", type(exc).__name__)

    def _run_stage(
        self,
        ctx: StageContext,
        workspace: Workspace,
        stage: Stage,
        key: str,
        index: int,
        total: int,
        base: float,
        span: float,
        timings: dict[str, float],
        cached: list[str],
    ) -> str:
        impl = self.stages[stage]
        ctx.cancel.raise_if_cancelled()
        key = chain_key(key, stage, impl.cache_key(ctx))
        ctx._stage, ctx._stage_index, ctx._stage_count = stage, index, total
        ctx._overall_base, ctx._overall_span = base, span
        ctx._last_emit_t, ctx._last_emit_p = 0.0, -1.0
        hit = workspace.load(stage, key, impl.output_type)
        if hit is not None:
            ctx.outputs[stage] = hit
            cached.append(stage.value)
            ctx._emit_progress(1.0, "resumed from checkpoint")
            self._after(ctx, stage)
            return key
        ctx._emit_progress(0.0, None)
        started = time.monotonic()
        try:
            with stage_span(stage.value, index, total, str(ctx.job_id)):
                output = impl.run(ctx)
        except CancelledError:
            raise
        except ScenshopError as exc:
            if exc.stage is None:
                exc.stage = stage
            raise
        except Exception as exc:
            # Message carries only the type: provider exceptions may embed user content.
            log.exception("stage %s failed", stage.value)
            msg = f"unexpected {type(exc).__name__} in stage '{stage.value}'"
            raise ScenshopError(msg, code=ErrorCode.INTERNAL, stage=stage) from exc
        timings[stage.value] = round(time.monotonic() - started, 3)
        workspace.save(stage, key, output)
        ctx.outputs[stage] = output
        ctx._emit_progress(1.0, None)
        self._announce(ctx, output)
        self._after(ctx, stage)
        return key

    @staticmethod
    def _after(ctx: StageContext, stage: Stage) -> None:
        if (
            stage is Stage.DETECT_LANGUAGE
        ):  # the user-facing confirmation gate (if any) is behind us
            ctx.sink.emit(StateChanged(job_id=ctx.job_id, state=JobState.RUNNING))

    @staticmethod
    def _announce(ctx: StageContext, output: StageOutput) -> None:
        for artifact in getattr(output, "artifacts", []):
            ctx.sink.emit(ArtifactReady(job_id=ctx.job_id, artifact=artifact))

    @staticmethod
    def _collect(ctx: StageContext) -> list[Artifact]:
        found: list[Artifact] = []
        for stage in (Stage.SUBTITLES, Stage.MIX, Stage.MUX):
            output = ctx.outputs.get(stage)
            found.extend(getattr(output, "artifacts", []))
        return found

    @staticmethod
    def _write_report(
        ctx: StageContext, timings: dict[str, float], cached: list[str], artifacts: list[Artifact]
    ) -> Artifact:
        """Metadata-only report: never contains transcript, translation or audio content."""
        data: dict[str, object] = {
            "job_id": str(ctx.job_id),
            "content_rating": ctx.rating.value,
            "target_lang": ctx.request.target_lang,
            "stage_seconds": timings,
            "resumed_stages": cached,
            "cost_usd": round(sum(c.usd for c in ctx.cost_lines), 6),
            "artifacts": [a.filename for a in artifacts],
            **ctx.notes,
        }
        detect = ctx.outputs.get(Stage.DETECT_LANGUAGE)
        if isinstance(detect, DetectOutput):
            data["source_lang"] = detect.source_lang
            data["detection_confidence"] = detect.detection.confidence
        translate = ctx.outputs.get(Stage.TRANSLATE)
        if isinstance(translate, TranslateOutput):
            data["units"] = len(translate.units)
            data["refused_unit_ids"] = [t.unit_id for t in translate.units if t.refused]
        fit = ctx.outputs.get(Stage.FIT)
        if isinstance(fit, FitOutput):
            data["fit_strategies"] = dict(Counter(r.strategy.value for r in fit.results))
            data["max_drift_s"] = max((r.drift_s for r in fit.results), default=0.0)
        path = ctx.outdir / f"{output_stem(ctx)}.report.json"
        write_json(path, data)
        return make_artifact(
            ctx,
            id_="report",
            kind=ArtifactKind.REPORT,
            path=path,
            mime="application/json",
            language=None,
        )
