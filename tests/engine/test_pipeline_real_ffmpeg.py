"""Subtitle job on a real video: fake speech/translation, real ffmpeg for extract and mux."""

import shutil
import subprocess
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest

from scenshop.adapters.fakes import FakeProviders
from scenshop.adapters.media.ffmpeg import FfmpegToolkit
from scenshop.adapters.stretch.ffmpeg_stretch import AtempoStretcher
from scenshop.domain.jobs import ArtifactKind, DubRequest, OutputSelection, SubtitleFormat
from scenshop.engine.cancel import CancelToken
from scenshop.engine.context import StageContext
from scenshop.engine.pipeline import PipelineEngine
from tests.engine.helpers import FixedGate, ListSink

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]


def _streams(path: Path) -> list[tuple[str, str, str]]:
    """``(codec_name, codec_type, language)`` per stream."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "csv=p=0",
         "-show_entries", "stream=codec_type,codec_name:stream_tags=language", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    rows = [line.split(",") for line in out.strip().splitlines()]
    return [(r[0], r[1], r[2] if len(r) > 2 else "") for r in rows]


def test_subtitles_are_embedded_as_a_tagged_soft_track(tmp_path: Path) -> None:
    video = tmp_path / "in" / "clip.mp4"
    video.parent.mkdir()
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=d=6:s=160x120:r=10",
         "-f", "lavfi", "-i", "sine=f=300:d=6", "-shortest", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)],
        check=True,
    )  # fmt: skip
    providers = FakeProviders().providers()
    providers.toolkit = cast("Any", FfmpegToolkit())
    request = DubRequest(
        input_path=video,
        outputs=OutputSelection(subtitles=True),
        target_lang="en",
        auto_confirm=True,
        subtitle_formats=[SubtitleFormat.SRT, SubtitleFormat.VTT],
    )
    ctx = StageContext(
        job_id=uuid4(), request=request, media_path=video, workdir=tmp_path / "work",
        outdir=tmp_path / "out", providers=providers, sink=ListSink(), gate=FixedGate(),
        cancel=CancelToken(),
    )  # fmt: skip
    artifacts = PipelineEngine().run(ctx)
    kinds = {a.kind for a in artifacts}
    assert {ArtifactKind.SUBTITLES, ArtifactKind.DUBBED_MEDIA, ArtifactKind.REPORT} <= kinds
    muxed = next(a for a in artifacts if a.kind is ArtifactKind.DUBBED_MEDIA)
    streams = _streams(muxed.path)
    assert streams[0][:2] == ("h264", "video")  # video is stream-copied
    assert ("mov_text", "subtitle", "eng") in streams  # soft sub, ISO 639-2 tagged
    assert sum(1 for _, kind, _ in streams if kind == "audio") == 1  # original audio untouched


def _make_video(path: Path, seconds: int = 8) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=d={seconds}:s=160x120:r=10",
         "-f", "lavfi", "-i", f"sine=f=300:d={seconds}", "-shortest", "-c:v", "libx264",
         "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=True,
    )  # fmt: skip


def _duration(path: Path, stream: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", "stream=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    return float(out.split()[0])


def test_dub_audio_is_mixed_with_real_ffmpeg_and_muxed_as_the_default_track(
    tmp_path: Path,
) -> None:
    video = tmp_path / "in" / "clip.mp4"
    _make_video(video)
    fakes = FakeProviders()
    providers = fakes.providers(separation=True)
    providers.toolkit = cast("Any", FfmpegToolkit())  # real mix, encode, loudnorm and mux
    providers.stretcher = AtempoStretcher()  # real time stretching
    request = DubRequest(
        input_path=video,
        outputs=OutputSelection(dub_audio=True, subtitles=True),
        target_lang="en",
        auto_confirm=True,
    )
    ctx = StageContext(
        job_id=uuid4(), request=request, media_path=video, workdir=tmp_path / "work",
        outdir=tmp_path / "out", providers=providers, sink=ListSink(), gate=FixedGate(),
        cancel=CancelToken(),
    )  # fmt: skip
    artifacts = PipelineEngine().run(ctx)
    kinds = {a.kind for a in artifacts}
    assert {ArtifactKind.DUB_AUDIO, ArtifactKind.DUBBED_MEDIA, ArtifactKind.REPORT} <= kinds

    dub = next(a for a in artifacts if a.kind is ArtifactKind.DUB_AUDIO)
    assert dub.path.suffix == ".m4a"
    assert _duration(dub.path, "a:0") == pytest.approx(
        8.0, abs=0.3
    )  # whole timeline, not just clips

    muxed = next(a for a in artifacts if a.kind is ArtifactKind.DUBBED_MEDIA)
    streams = _streams(muxed.path)
    assert streams[0][:2] == ("h264", "video")
    audio = [s for s in streams if s[1] == "audio"]
    assert audio[0][2] == "eng"  # the dub is the first (default) audio track
    assert len(audio) == 2  # dub plus the untouched original
    assert ("mov_text", "subtitle", "eng") in streams
