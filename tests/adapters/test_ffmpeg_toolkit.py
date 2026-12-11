import shutil
import subprocess
from pathlib import Path

import pytest

from scenshop.adapters.media.ffmpeg import FfmpegToolkit, parse_probe
from scenshop.domain.errors import ErrorCode, MediaError, ToolError
from scenshop.domain.media import StreamKind
from scenshop.domain.mux import MuxSpec, SubtitleTrack

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed"),
]

SRT = "1\n00:00:00,000 --> 00:00:01,500\nHello there\n\n2\n00:00:01,500 --> 00:00:02,000\nBye\n"


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("media")
    video = d / "clip.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc=d=2:s=160x120:r=10",
        "-f", "lavfi", "-i", "sine=f=440:d=2:r=44100",
        "-c:v", "mpeg4", "-c:a", "aac", "-metadata:s:a:0", "language=jpn", str(video),
    )  # fmt: skip
    audio = d / "voice.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=300:d=2:r=44100", "-ac", "2", str(audio))
    dub = d / "dub.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=600:d=2:r=48000", "-ac", "1", str(dub))
    srt = d / "subs.srt"
    srt.write_text(SRT)
    return {"video": video, "audio": audio, "dub": dub, "srt": srt}


@pytest.fixture
def tk() -> FfmpegToolkit:
    return FfmpegToolkit()


def test_probe_video(tk: FfmpegToolkit, media: dict[str, Path]) -> None:
    info = tk.probe(media["video"])
    assert info.has_video
    assert info.duration_s == pytest.approx(2.0, abs=0.3)
    assert len(info.video_streams) == 1
    assert info.video_streams[0].width == 160
    assert info.primary_audio is not None
    assert info.primary_audio.language == "jpn"
    assert info.primary_audio.sample_rate == 44100


def test_probe_audio_only(tk: FfmpegToolkit, media: dict[str, Path]) -> None:
    info = tk.probe(media["audio"])
    assert not info.has_video
    assert info.primary_audio is not None
    assert info.primary_audio.channels == 2


def test_probe_errors(tk: FfmpegToolkit, tmp_path: Path) -> None:
    with pytest.raises(MediaError) as missing:
        tk.probe(tmp_path / "nope.mp4")
    assert missing.value.code == ErrorCode.MEDIA_NOT_FOUND
    junk = tmp_path / "junk.mp4"
    junk.write_text("this is not media")
    with pytest.raises(MediaError) as bad:
        tk.probe(junk)
    assert bad.value.code == ErrorCode.MEDIA_UNSUPPORTED


def test_missing_binary_is_tool_error(tmp_path: Path, media: dict[str, Path]) -> None:
    broken = FfmpegToolkit(ffmpeg="/no/ffmpeg", ffprobe="/no/ffprobe")
    with pytest.raises(ToolError) as exc:
        broken.probe(media["video"])
    assert exc.value.code == ErrorCode.TOOL_MISSING


def test_extract_audio_mono_16k(tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path) -> None:
    out = tk.extract_audio(media["video"], tmp_path / "a" / "x.wav")
    info = tk.probe(out)
    assert info.primary_audio is not None
    assert (info.primary_audio.sample_rate, info.primary_audio.channels) == (16000, 1)
    assert info.primary_audio.codec == "pcm_s16le"


def test_extract_audio_window_and_stereo(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    out = tk.extract_audio(
        media["audio"],
        tmp_path / "w.wav",
        sample_rate=48000,
        channels=2,
        start_s=0.5,
        duration_s=1.0,
    )
    info = tk.probe(out)
    assert info.duration_s == pytest.approx(1.0, abs=0.1)
    assert info.primary_audio is not None
    assert (info.primary_audio.sample_rate, info.primary_audio.channels) == (48000, 2)


@pytest.mark.skipif(
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False
    ).stdout.find("loudnorm")
    < 0,
    reason="ffmpeg lacks loudnorm",
)
def test_loudnorm_reports_and_writes(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    report = tk.loudnorm(media["audio"], tmp_path / "n.wav", target_lufs=-16.0)
    assert report.target_lufs == -16.0
    assert report.input_lufs < 0
    assert (tmp_path / "n.wav").is_file()
    assert tk.probe(tmp_path / "n.wav").primary_audio is not None


def test_mux_mp4_dub_original_and_soft_subs(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    out = tk.mux(
        MuxSpec(
            media=media["video"],
            output=tmp_path / "out.mp4",
            dub_audio=media["dub"],
            dub_language="en",
            subtitles=[SubtitleTrack(path=media["srt"], language="en", default=True)],
        )
    )
    info = tk.probe(out)
    assert len(info.video_streams) == 1
    assert info.video_streams[0].codec == "mpeg4"  # copied, not re-encoded
    assert [s.language for s in info.audio_streams] == ["eng", "jpn"]
    assert info.audio_streams[0].default
    assert not info.audio_streams[1].default
    assert [s.codec for s in info.subtitle_streams] == ["mov_text"]
    assert info.subtitle_streams[0].language == "eng"


def test_mux_mkv_replace_original_audio(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    out = tk.mux(
        MuxSpec(
            media=media["video"],
            output=tmp_path / "out.mkv",
            dub_audio=media["dub"],
            dub_language="es",
            keep_original_audio=False,
            subtitles=[SubtitleTrack(path=media["srt"], language="es")],
        )
    )
    info = tk.probe(out)
    assert [s.language for s in info.audio_streams] == ["spa"]
    assert [s.codec for s in info.subtitle_streams] == ["subrip"]


def test_mux_subtitles_only_keeps_original_audio(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    out = tk.mux(
        MuxSpec(
            media=media["video"],
            output=tmp_path / "subs.mp4",
            subtitles=[SubtitleTrack(path=media["srt"], language="fr")],
        )
    )
    info = tk.probe(out)
    assert [s.language for s in info.audio_streams] == ["jpn"]
    assert info.audio_streams[0].codec == "aac"
    assert len(info.subtitle_streams) == 1


def test_mux_audio_only_input_to_m4a(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    out = tk.mux(
        MuxSpec(
            media=media["audio"],
            output=tmp_path / "dub.m4a",
            dub_audio=media["dub"],
            dub_language="de",
            subtitles=[SubtitleTrack(path=media["srt"], language="de")],  # ignored: no video
        )
    )
    info = tk.probe(out)
    assert not info.has_video
    assert not info.subtitle_streams
    assert [s.kind for s in info.streams] == [StreamKind.AUDIO, StreamKind.AUDIO]


def test_mux_single_track_container_gets_only_the_dub(
    tk: FfmpegToolkit, media: dict[str, Path], tmp_path: Path
) -> None:
    out = tk.mux(
        MuxSpec(
            media=media["audio"],
            output=tmp_path / "dub.mp3",
            dub_audio=media["dub"],
            dub_language="it",
        )
    )
    assert len(tk.probe(out).audio_streams) == 1


def test_parse_probe_handles_missing_fields() -> None:
    info = parse_probe(
        Path("x.bin"),
        {
            "format": {"format_name": "weird", "duration": "N/A"},
            "streams": [
                {"index": 0, "codec_type": "attachment"},
                {"index": 1, "codec_type": "audio", "tags": {"language": "und"}},
            ],
        },
    )
    assert info.duration_s is None
    assert info.streams[0].kind == StreamKind.DATA
    assert info.streams[1].language is None


def test_can_copy_audio_rules() -> None:
    from scenshop.adapters.media.ffmpeg import _can_copy_audio

    assert _can_copy_audio("aac", ".mp4")
    assert not _can_copy_audio("pcm_s16le", ".mp4")
    assert _can_copy_audio("pcm_s16le", ".mkv")
    assert not _can_copy_audio("aac", ".webm")
    assert not _can_copy_audio(None, ".mp4")
    assert not _can_copy_audio("aac", ".mp3")
