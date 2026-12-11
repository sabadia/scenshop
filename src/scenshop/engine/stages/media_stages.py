"""Probe and audio extraction."""

from scenshop.domain.errors import ErrorCode, MediaError
from scenshop.domain.stage_outputs import ExtractOutput, ProbeOutput, StageOutput
from scenshop.domain.stages import Stage
from scenshop.engine.context import StageContext
from scenshop.engine.stage import PipelineStage


class ProbeStage(PipelineStage):
    name = Stage.PROBE
    output_type = ProbeOutput
    weight = 1.0

    def run(self, ctx: StageContext) -> StageOutput:
        media = ctx.providers.toolkit.probe(ctx.media_path)
        if media.primary_audio is None:
            msg = "the file has no audio stream to transcribe or dub"
            raise MediaError(msg, code=ErrorCode.NO_AUDIO_STREAM)
        ctx.progress(1.0)
        return ProbeOutput(media=media)


class ExtractAudioStage(PipelineStage):
    name = Stage.EXTRACT_AUDIO
    output_type = ExtractOutput
    weight = 1.0

    def cache_key(self, ctx: StageContext) -> str:
        return f"dub={ctx.request.outputs.dub_audio}"

    def run(self, ctx: StageContext) -> StageOutput:
        media = ctx.out(Stage.PROBE, ProbeOutput).media
        primary = media.primary_audio
        assert primary is not None  # guaranteed by ProbeStage
        toolkit = ctx.providers.toolkit
        asr = toolkit.extract_audio(ctx.media_path, ctx.work("asr.wav"), stream_index=primary.index)
        ctx.progress(0.5)
        hq = None
        if ctx.request.outputs.dub_audio:
            hq = toolkit.extract_audio(
                ctx.media_path,
                ctx.work("hq.wav"),
                stream_index=primary.index,
                sample_rate=48000,
                channels=2,
            )
        ctx.progress(1.0)
        return ExtractOutput(asr_wav=asr, hq_wav=hq, files=[p for p in (asr, hq) if p])
