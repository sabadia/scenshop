"""Language detection, separation, transcription, diarization, segmentation."""

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.events import AwaitingConfirmation
from scenshop.domain.stage_outputs import (
    DetectOutput,
    DiarizeOutput,
    ExtractOutput,
    SegmentOutput,
    SeparateOutput,
    StageOutput,
    TranscribeOutput,
)
from scenshop.domain.stages import Stage
from scenshop.engine.budget import enforce_estimate, preflight
from scenshop.engine.context import StageContext
from scenshop.engine.language import detect_language
from scenshop.engine.segmentation import segment_transcript
from scenshop.engine.stage import PipelineStage
from scenshop.speech.aggregate import LOW_CONFIDENCE
from scenshop.speech.filters import filter_transcript


class DetectLanguageStage(PipelineStage):
    name = Stage.DETECT_LANGUAGE
    output_type = DetectOutput
    weight = 2.0

    def cache_key(self, ctx: StageContext) -> str:
        r = ctx.request
        stt = ctx.providers.stt.name if ctx.providers.stt else ""
        return f"{stt}|{r.source_lang}|{r.auto_confirm}|{r.max_cost_usd}"

    def run(self, ctx: StageContext) -> StageOutput:
        stt = ctx.providers.need(ctx.providers.stt, "speech-to-text")
        audio = ctx.out(Stage.EXTRACT_AUDIO, ExtractOutput).asr_wav
        detection = detect_language(stt, audio, ctx.work("detect"), progress=ctx.progress)
        ctx.progress(1.0, f"detected {detection.language} ({detection.confidence:.0%})")
        request = ctx.request
        if request.source_lang is not None:
            source = request.source_lang
        elif request.auto_confirm:
            if detection.confidence < LOW_CONFIDENCE:
                msg = (
                    f"language detection is unsure ({detection.language}, "
                    f"{detection.confidence:.0%}); pass --from to choose the source language"
                )
                raise ScenshopError(msg, code=ErrorCode.LANGUAGE_NOT_DETECTED)
            source = detection.language
        else:
            shown = preflight(ctx, detection.language)
            ctx.sink.emit(
                AwaitingConfirmation(job_id=ctx.job_id, detection=detection, cost_estimate=shown)
            )
            source = ctx.gate.confirm(detection, shown)
        enforce_estimate(ctx, preflight(ctx, source))  # the final language, before any paid call
        if request.outputs.dub_audio and source == request.target_lang:
            msg = f"the audio is already in '{source}'; choose a different target language"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        return DetectOutput(detection=detection, source_lang=source)


class SeparateStage(PipelineStage):
    name = Stage.SEPARATE
    output_type = SeparateOutput
    weight = 8.0

    def cache_key(self, ctx: StageContext) -> str:
        return ctx.providers.separator.name if ctx.providers.separator else ""

    def run(self, ctx: StageContext) -> StageOutput:
        separator = ctx.providers.need(ctx.providers.separator, "separation")
        hq = ctx.out(Stage.EXTRACT_AUDIO, ExtractOutput).hq_wav
        assert hq is not None  # extracted for dub jobs
        result = separator.separate(hq, ctx.work("stems"), ctx.progress)
        ctx.progress(1.0)
        return SeparateOutput(
            vocals=result.vocals,
            background=result.background,
            files=[result.vocals, result.background],
        )


class TranscribeStage(PipelineStage):
    name = Stage.TRANSCRIBE
    output_type = TranscribeOutput
    weight = 12.0

    def cache_key(self, ctx: StageContext) -> str:
        return ctx.providers.stt.name if ctx.providers.stt else ""

    def run(self, ctx: StageContext) -> StageOutput:
        stt = ctx.providers.need(ctx.providers.stt, "speech-to-text")
        source = ctx.out(Stage.DETECT_LANGUAGE, DetectOutput).source_lang
        audio = ctx.out(Stage.EXTRACT_AUDIO, ExtractOutput).asr_wav
        if ctx.has(Stage.SEPARATE):  # cleaner speech without music/effects
            stem = ctx.out(Stage.SEPARATE, SeparateOutput).vocals
            # stems are stereo at 44.1 kHz; the STT adapters expect 16 kHz mono
            audio = ctx.providers.toolkit.extract_audio(stem, ctx.work("vocals.16k.wav"))
        raw = stt.transcribe(audio, source, ctx.progress)
        transcript, report = filter_transcript(raw)
        ctx.notes["transcript_filter"] = {
            "kept": report.kept,
            "dropped": report.dropped,
            **report.reasons,
        }
        ctx.progress(1.0)
        return TranscribeOutput(transcript=transcript)


class DiarizeStage(PipelineStage):
    name = Stage.DIARIZE
    output_type = DiarizeOutput
    weight = 4.0

    def cache_key(self, ctx: StageContext) -> str:
        return ctx.providers.diarizer.name if ctx.providers.diarizer else ""

    def run(self, ctx: StageContext) -> StageOutput:
        diarizer = ctx.providers.need(ctx.providers.diarizer, "diarization")
        transcript = ctx.out(Stage.TRANSCRIBE, TranscribeOutput).transcript
        audio = ctx.out(Stage.EXTRACT_AUDIO, ExtractOutput).asr_wav
        if ctx.has(Stage.SEPARATE):
            audio = ctx.out(Stage.SEPARATE, SeparateOutput).vocals
        result = diarizer.diarize(audio, transcript, ctx.progress)
        ctx.progress(1.0)
        return DiarizeOutput(transcript=result)


class SegmentStage(PipelineStage):
    name = Stage.SEGMENT
    output_type = SegmentOutput
    weight = 1.0

    def run(self, ctx: StageContext) -> StageOutput:
        source = (
            ctx.out(Stage.DIARIZE, DiarizeOutput).transcript
            if ctx.has(Stage.DIARIZE)
            else ctx.out(Stage.TRANSCRIBE, TranscribeOutput).transcript
        )
        units = segment_transcript(source)
        if not units:
            msg = "no speech was found in the media"
            raise ScenshopError(msg, code=ErrorCode.LANGUAGE_NOT_DETECTED)
        ctx.progress(1.0)
        return SegmentOutput(units=units)
