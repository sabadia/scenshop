"""Synthesis, fitting, mixing and muxing."""

import uuid
from itertools import pairwise

from scenshop.domain.audio import TimelineClip
from scenshop.domain.dubbing import SynthClip
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.jobs import Artifact, ArtifactKind
from scenshop.domain.mux import MuxSpec, SubtitleTrack
from scenshop.domain.stage_outputs import (
    FitOutput,
    MixOutput,
    MuxOutput,
    ProbeOutput,
    SegmentOutput,
    SeparateOutput,
    StageOutput,
    SubtitlesOutput,
    SynthesizeOutput,
    TranslateOutput,
)
from scenshop.domain.stages import Stage
from scenshop.engine.budget import enforce_spent
from scenshop.engine.cloning import clone_speaker_voices
from scenshop.engine.context import StageContext
from scenshop.engine.fitting import FitDeps, fit_unit
from scenshop.engine.stage import PipelineStage
from scenshop.engine.stages.text_stages import make_artifact, output_stem
from scenshop.ports.translate import UsageReporting

DEFAULT_BLEED_DB = -18.0


def assign_voices(
    speakers: list[str | None], voice_ids: list[str], forced: str | None
) -> dict[str, str]:
    """Map each speaker to a stock voice, cycling through the available voices."""
    if forced is not None:
        return {(s or "speaker"): forced for s in speakers} or {"speaker": forced}
    ordered: list[str] = []
    for s in speakers:
        key = s or "speaker"
        if key not in ordered:
            ordered.append(key)
    if not voice_ids:
        return {}
    return {key: voice_ids[i % len(voice_ids)] for i, key in enumerate(ordered)}


class SynthesizeStage(PipelineStage):
    name = Stage.SYNTHESIZE
    output_type = SynthesizeOutput
    weight = 25.0

    def cache_key(self, ctx: StageContext) -> str:
        syn = ctx.providers.synthesizer.name if ctx.providers.synthesizer else ""
        key = f"{syn}|{ctx.request.voice}"
        if ctx.request.clone_voice:
            # cloned voices are deleted when a job ends, so a resumed job must clone again
            key += f"|clone|{uuid.uuid4().hex}"
        return key

    def run(self, ctx: StageContext) -> StageOutput:
        synth = ctx.providers.need(ctx.providers.synthesizer, "speech synthesis")
        units = ctx.out(Stage.SEGMENT, SegmentOutput).units
        translated = {t.unit_id: t for t in ctx.out(Stage.TRANSLATE, TranslateOutput).units}
        target = ctx.request.target_lang
        voices = assign_voices(
            [u.speaker for u in units],
            [v.id for v in synth.voices(target)],
            ctx.request.voice,
        )
        if not voices:
            msg = f"provider '{synth.name}' has no voices for '{target}'"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        if ctx.request.clone_voice:
            voices = clone_speaker_voices(ctx, synth, voices)
        clips: list[SynthClip] = []
        todo = [u for u in units if not translated[u.id].refused]
        for i, unit in enumerate(todo):
            voice = voices[unit.speaker or "speaker"]
            out = ctx.work("clips", f"unit_{unit.id:05d}.wav")
            clips.append(
                synth.synthesize(
                    translated[unit.id].text,
                    voice=voice,
                    language=target,
                    out_path=out,
                    unit_id=unit.id,
                )
            )
            enforce_spent(ctx)  # stop at the cost limit, not after the whole job
            ctx.progress((i + 1) / len(todo))
        if isinstance(synth, UsageReporting):  # metadata only: never any text
            usage = synth.usage()
            if usage:
                costs = [u.cost_usd for u in usage]
                ctx.notes["synthesis"] = {
                    "provider": synth.name,
                    "clips": len(clips),
                    "characters": sum(u.characters for u in usage),
                    "cost_usd": None if None in costs else round(sum(c or 0.0 for c in costs), 6),
                    "cost_is_estimate": True,
                }
        return SynthesizeOutput(clips=clips, voices=voices, files=[c.path for c in clips])


class FitStage(PipelineStage):
    name = Stage.FIT
    output_type = FitOutput
    weight = 6.0

    def cache_key(self, ctx: StageContext) -> str:
        return "v1"

    def run(self, ctx: StageContext) -> StageOutput:
        synth = ctx.providers.need(ctx.providers.synthesizer, "speech synthesis")
        stretcher = ctx.providers.need(ctx.providers.stretcher, "time stretching")
        translator = ctx.providers.need(ctx.providers.translator, "translation")
        ordered = sorted(ctx.out(Stage.SEGMENT, SegmentOutput).units, key=lambda u: u.start)
        units = {u.id: u for u in ordered}
        next_start = {a.id: b.start for a, b in pairwise(ordered)}
        translated = {t.unit_id: t for t in ctx.out(Stage.TRANSLATE, TranslateOutput).units}
        synthesized = ctx.out(Stage.SYNTHESIZE, SynthesizeOutput)
        target = ctx.request.target_lang
        fitted: list[SynthClip] = []
        results = []
        for i, clip in enumerate(synthesized.clips):
            unit = units[clip.unit_id]
            voice = clip.voice

            def resynth(text: str, unit_id: int = unit.id, voice: str = voice) -> SynthClip:
                return synth.synthesize(
                    text,
                    voice=voice,
                    language=target,
                    out_path=ctx.work("clips", f"unit_{unit_id:05d}.retry.wav"),
                    unit_id=unit_id,
                )

            def shorten(text: str, cap: int) -> str:
                shorter = translator.shorten(
                    text, language=target, max_chars=cap, rating=ctx.rating
                )
                return shorter if shorter else text

            def stretch(path, ratio: float, unit_id: int = unit.id):
                dst = ctx.work("clips", f"unit_{unit_id:05d}.fit.wav")
                return stretcher.stretch(path, dst, ratio)

            outcome = fit_unit(
                unit,
                translated[unit.id].text,
                clip,
                FitDeps(synthesize=resynth, retranslate=shorten, stretch=stretch),
                max_drift=max(next_start.get(unit.id, float("inf")) - unit.budget_end, 0.0),
            )
            results.append(outcome.result)
            if outcome.clip is not None:
                fitted.append(outcome.clip)
            ctx.progress((i + 1) / max(len(synthesized.clips), 1))
        return FitOutput(clips=fitted, results=results, files=[c.path for c in fitted])


class MixStage(PipelineStage):
    name = Stage.MIX
    output_type = MixOutput
    weight = 5.0

    def cache_key(self, ctx: StageContext) -> str:
        return f"{ctx.request.keep_original_audio}"

    def run(self, ctx: StageContext) -> StageOutput:
        toolkit = ctx.providers.toolkit
        media = ctx.out(Stage.PROBE, ProbeOutput).media
        units = {u.id: u for u in ctx.out(Stage.SEGMENT, SegmentOutput).units}
        fit = ctx.out(Stage.FIT, FitOutput)
        timeline = [TimelineClip(path=c.path, start_s=units[c.unit_id].start) for c in fit.clips]
        windows = [
            (units[c.unit_id].start, units[c.unit_id].start + c.duration_s) for c in fit.clips
        ]
        background = vocals = None
        if ctx.has(Stage.SEPARATE):
            stems = ctx.out(Stage.SEPARATE, SeparateOutput)
            background, vocals = stems.background, stems.vocals
        duration = media.duration_s or max((end for _, end in windows), default=0.0)
        raw = toolkit.mix_dub(
            timeline,
            duration,
            ctx.work("mix.wav"),
            background=background,
            original_vocals=vocals,
            dub_windows=windows,
            original_bleed_db=DEFAULT_BLEED_DB,
            work_dir=ctx.work("mix"),
        )
        ctx.progress(0.5)
        normalized = ctx.work("mix.norm.wav")
        report = toolkit.loudnorm(raw, normalized)
        ctx.notes["loudness_input_lufs"] = report.input_lufs
        target = ctx.request.target_lang
        final = toolkit.encode_audio(
            normalized, ctx.outdir / f"{output_stem(ctx)}.{target}.dub.m4a"
        )
        ctx.progress(1.0)
        artifact = make_artifact(
            ctx,
            id_="dub-audio",
            kind=ArtifactKind.DUB_AUDIO,
            path=final,
            mime="audio/mp4",
            language=target,
        )
        return MixOutput(dub_track=final, artifacts=[artifact], files=[final])


class MuxStage(PipelineStage):
    name = Stage.MUX
    output_type = MuxOutput
    weight = 3.0

    def cache_key(self, ctx: StageContext) -> str:
        r = ctx.request
        return f"{r.keep_original_audio}|{r.embed_subtitles}"

    def run(self, ctx: StageContext) -> StageOutput:
        request = ctx.request
        target = request.target_lang
        dub: MixOutput | None = ctx.out(Stage.MIX, MixOutput) if ctx.has(Stage.MIX) else None
        subs: list[SubtitleTrack] = []
        if ctx.has(Stage.SUBTITLES) and request.embed_subtitles:
            for a in ctx.out(Stage.SUBTITLES, SubtitlesOutput).artifacts:
                if a.language == target and a.filename.endswith(".srt"):
                    subs = [SubtitleTrack(path=a.path, language=target, default=dub is None)]
                    break
        suffix = ctx.media_path.suffix or ".mkv"
        output = ctx.outdir / f"{output_stem(ctx)}.{target}{suffix}"
        spec = MuxSpec(
            media=ctx.media_path,
            output=output,
            dub_audio=dub.dub_track if dub else None,
            dub_language=target if dub else None,
            keep_original_audio=request.keep_original_audio,
            subtitles=subs,
        )
        ctx.providers.toolkit.mux(spec)
        ctx.progress(1.0)
        artifact: Artifact = make_artifact(
            ctx,
            id_="dubbed-media",
            kind=ArtifactKind.DUBBED_MEDIA,
            path=output,
            mime="video/x-matroska" if suffix == ".mkv" else "video/mp4",
            language=target,
        )
        return MuxOutput(artifacts=[artifact], files=[output])
