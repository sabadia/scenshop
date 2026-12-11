"""Decide which stages a request needs."""

from scenshop.domain.jobs import DubRequest
from scenshop.domain.media import MediaInfo
from scenshop.domain.stages import STAGE_ORDER, Stage
from scenshop.ports.providers import Providers


def needs_mux(request: DubRequest, media: MediaInfo) -> bool:
    """Only videos get a new container; audio-only dubs are delivered as the dub track itself."""
    if not media.has_video:
        return False
    return request.outputs.dub_audio or (request.outputs.subtitles and request.embed_subtitles)


def plan_rest(request: DubRequest, media: MediaInfo, providers: Providers) -> list[Stage]:
    """Stages after probe/extract, in execution order."""
    wanted: set[Stage] = {Stage.DETECT_LANGUAGE, Stage.TRANSCRIBE, Stage.SEGMENT, Stage.TRANSLATE}
    if request.outputs.subtitles:
        wanted.add(Stage.SUBTITLES)
    if request.outputs.dub_audio:
        wanted |= {Stage.SYNTHESIZE, Stage.FIT, Stage.MIX}
        if providers.separator is not None:
            wanted.add(Stage.SEPARATE)
        if providers.diarizer is not None:
            wanted.add(Stage.DIARIZE)
    if needs_mux(request, media):
        wanted.add(Stage.MUX)
    return [s for s in STAGE_ORDER if s in wanted]
