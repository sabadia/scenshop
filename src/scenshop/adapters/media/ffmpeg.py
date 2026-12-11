"""ffmpeg/ffprobe implementation of the ``MediaToolkit`` port."""

import json
import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from scenshop.adapters.media import mixing
from scenshop.domain.audio import TimelineClip
from scenshop.domain.errors import ErrorCode, MediaError, ToolError
from scenshop.domain.language import to_iso639_2
from scenshop.domain.media import MediaInfo, Stream, StreamKind
from scenshop.domain.mux import LoudnessReport, MuxSpec, SubtitleTrack

_MP4_FAMILY = {".mp4", ".m4v", ".mov", ".m4a"}
_MATROSKA = {".mkv", ".mka"}
_WEBM = {".webm"}
_AUDIO_ONLY = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".mka"}
_SINGLE_TRACK = {".wav", ".mp3", ".flac", ".ogg", ".opus"}
# codecs that can be stream-copied into a container (None = anything)
_COPYABLE_AUDIO: dict[str, set[str] | None] = {
    ".mkv": None,
    ".mka": None,
    ".mp4": {"aac", "mp3", "ac3", "eac3", "opus", "alac", "flac"},
    ".m4v": {"aac", "mp3", "ac3", "eac3", "opus", "alac", "flac"},
    ".mov": {"aac", "mp3", "ac3", "eac3", "alac", "pcm_s16le", "pcm_s24le"},
    ".m4a": {"aac", "alac", "mp3"},
    ".webm": {"opus", "vorbis"},
}


def _can_copy_audio(codec: str | None, out_ext: str) -> bool:
    if out_ext not in _COPYABLE_AUDIO:
        return False
    allowed = _COPYABLE_AUDIO[out_ext]
    return allowed is None or (codec is not None and codec in allowed)


def _fps(value: str | None) -> float | None:
    if not value or "/" not in value:
        return None
    num, _, den = value.partition("/")
    try:
        return round(float(num) / float(den), 3) if float(den) else None
    except ValueError:
        return None


def parse_probe(path: Path, data: dict[str, Any]) -> MediaInfo:
    """Convert ``ffprobe -print_format json`` output into ``MediaInfo``."""
    fmt = data.get("format", {})
    streams: list[Stream] = []
    for s in data.get("streams", []):
        kind_name = s.get("codec_type", "data")
        kind = (
            StreamKind(kind_name) if kind_name in StreamKind._value2member_map_ else StreamKind.DATA
        )
        tags = {k.lower(): v for k, v in (s.get("tags") or {}).items()}
        disp = s.get("disposition") or {}
        duration = s.get("duration")
        streams.append(
            Stream(
                index=int(s["index"]),
                kind=kind,
                codec=s.get("codec_name"),
                language=tags.get("language") if tags.get("language") != "und" else None,
                title=tags.get("title"),
                duration_s=float(duration) if duration not in (None, "N/A") else None,
                default=bool(disp.get("default")),
                channels=s.get("channels"),
                sample_rate=int(s["sample_rate"]) if s.get("sample_rate") else None,
                width=s.get("width"),
                height=s.get("height"),
                fps=_fps(s.get("avg_frame_rate")) if kind == StreamKind.VIDEO else None,
                attached_pic=bool(disp.get("attached_pic")),
            )
        )
    duration = fmt.get("duration")
    return MediaInfo(
        path=path,
        container=fmt.get("format_name", "unknown"),
        duration_s=float(duration) if duration not in (None, "N/A") else None,
        size_bytes=int(fmt.get("size", 0) or 0),
        bit_rate=int(fmt["bit_rate"]) if fmt.get("bit_rate") else None,
        streams=streams,
    )


def _last_json_object(text: str) -> dict[str, Any]:
    """loudnorm prints its JSON summary at the end of stderr."""
    matches = re.findall(r"\{[^{}]*\}", text, flags=re.DOTALL)
    if not matches:
        msg = "loudnorm produced no measurement"
        raise ToolError(msg, code=ErrorCode.TOOL_FAILED)
    return json.loads(matches[-1])


# Untrusted media may be a playlist or descriptor that points at network URLs or other protocols
# (a server-side request forgery vector). Plain local files are all this tool ever needs.
SAFE_INPUT = ("-protocol_whitelist", "file")


def media_input(path: Path) -> list[str]:
    """``-i`` for a file we did not create, restricted to the local file protocol."""
    return [*SAFE_INPUT, "-i", str(path)]


class FfmpegToolkit:
    def __init__(self, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe") -> None:
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe

    # ---- process helper --------------------------------------------------
    def _run(
        self, args: Sequence[str], *, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                list(args), capture_output=True, text=True, check=False, timeout=timeout
            )
        except FileNotFoundError as exc:
            msg = f"required tool not found: {args[0]} (install ffmpeg)"
            raise ToolError(msg, code=ErrorCode.TOOL_MISSING) from exc
        except subprocess.TimeoutExpired as exc:
            msg = f"{Path(args[0]).name} timed out"
            raise ToolError(msg, retryable=True) from exc
        return proc

    def _ffmpeg(
        self, args: Sequence[str], *, loglevel: str = "error"
    ) -> subprocess.CompletedProcess[str]:
        proc = self._run([self.ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", loglevel, *args])
        if proc.returncode != 0:
            tail = proc.stderr.strip().splitlines()[-3:]
            msg = "ffmpeg failed: " + " | ".join(tail)
            raise ToolError(msg)
        return proc

    # ---- port ------------------------------------------------------------
    def probe(self, path: Path) -> MediaInfo:
        if not path.is_file():
            msg = f"media file not found: {path}"
            raise MediaError(msg, code=ErrorCode.MEDIA_NOT_FOUND)
        proc = self._run(
            [
                self.ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                *SAFE_INPUT,
                str(path),
            ]
        )
        if proc.returncode != 0:
            lines = proc.stderr.strip().splitlines()
            msg = f"cannot read media: {lines[-1] if lines else path}"
            raise MediaError(msg)
        return parse_probe(path, json.loads(proc.stdout))

    def extract_audio(
        self,
        src: Path,
        dst: Path,
        *,
        stream_index: int | None = None,
        sample_rate: int = 16000,
        channels: int = 1,
        start_s: float | None = None,
        duration_s: float | None = None,
    ) -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        args: list[str] = []
        if start_s is not None:
            args += ["-ss", f"{start_s:.3f}"]
        args += media_input(src)
        if duration_s is not None:
            args += ["-t", f"{duration_s:.3f}"]
        args += ["-map", "0:a:0" if stream_index is None else f"0:{stream_index}"]
        args += [
            "-vn",
            "-ac",
            str(channels),
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(dst),
        ]
        self._ffmpeg(args)
        return dst

    def loudnorm(self, src: Path, dst: Path, *, target_lufs: float = -16.0) -> LoudnessReport:
        tp, lra = -1.5, 11.0
        first = self._ffmpeg(
            [
                "-i", str(src), "-af",
                f"loudnorm=I={target_lufs}:TP={tp}:LRA={lra}:print_format=json",
                "-f", "null", "-",
            ],
            loglevel="info",  # loudnorm prints its measurement at info level
        )  # fmt: skip
        m = _last_json_object(first.stderr)
        second = (
            f"loudnorm=I={target_lufs}:TP={tp}:LRA={lra}"
            f":measured_I={m['input_i']}:measured_TP={m['input_tp']}"
            f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}"
            f":offset={m['target_offset']}:linear=true"
        )
        dst.parent.mkdir(parents=True, exist_ok=True)
        self._ffmpeg(["-i", str(src), "-af", second, "-ar", "48000", str(dst)])
        return LoudnessReport(
            target_lufs=target_lufs,
            input_lufs=float(m["input_i"]),
            input_true_peak=float(m["input_tp"]),
            input_lra=float(m["input_lra"]),
        )

    def mix_dub(
        self,
        clips: list[TimelineClip],
        duration_s: float,
        dst: Path,
        *,
        background: Path | None = None,
        original_vocals: Path | None = None,
        dub_windows: list[tuple[float, float]] | None = None,
        original_bleed_db: float = -18.0,
        duck_background: bool = True,
        work_dir: Path,
    ) -> Path:
        work_dir.mkdir(parents=True, exist_ok=True)
        dst.parent.mkdir(parents=True, exist_ok=True)
        # 1. sum the clips onto mono buses in batches (bounded open files and graph size)
        buses: list[Path] = []
        for n, group in enumerate(mixing.batches(clips)):
            bus = mixing.bus_path(work_dir, n)
            inputs = [arg for clip in group for arg in ("-i", str(clip.path))]
            self._ffmpeg(
                [*inputs, "-filter_complex", mixing.bus_graph(group), "-map", "[bus]",
                 "-c:a", "pcm_f32le", str(bus)]
            )  # fmt: skip
            buses.append(bus)
        # 2. combine buses with the background and the gated original vocals
        bus_inputs = (
            [arg for bus in buses for arg in ("-i", str(bus))]
            if buses
            else mixing.silence_input(duration_s)
        )
        graph, _ = mixing.final_graph(
            n_buses=max(len(buses), 1),
            duration_s=duration_s,
            has_background=background is not None,
            has_vocals=original_vocals is not None,
            windows=dub_windows or [],
            bleed_db=original_bleed_db,
            duck=duck_background,
        )
        extra = [arg for stem in (background, original_vocals) if stem for arg in ("-i", str(stem))]
        self._ffmpeg(
            [*bus_inputs, *extra, "-filter_complex", graph, "-map", "[out]",
             "-ar", str(mixing.RATE), "-c:a", "pcm_s16le", str(dst)]
        )  # fmt: skip
        return dst

    def encode_audio(self, src: Path, dst: Path, *, bitrate: str = "192k") -> Path:
        dst.parent.mkdir(parents=True, exist_ok=True)
        extra = ["-movflags", "+faststart"] if dst.suffix.lower() in {".m4a", ".mp4"} else []
        self._ffmpeg(
            ["-i", str(src), "-vn", *self._audio_codec_args(dst.suffix.lower(), 0, bitrate),
             *extra, str(dst)]
        )  # fmt: skip
        return dst

    def mux(self, spec: MuxSpec) -> Path:
        info = self.probe(spec.media)
        out_ext = spec.output.suffix.lower()
        keep_video = any(not s.attached_pic for s in info.video_streams) and (
            out_ext not in _AUDIO_ONLY
        )
        single_track = out_ext in _SINGLE_TRACK

        inputs = media_input(spec.media)
        next_input = 1
        dub_input: int | None = None
        if spec.dub_audio is not None:
            inputs += ["-i", str(spec.dub_audio)]
            dub_input, next_input = next_input, next_input + 1
        subs: list[tuple[int, SubtitleTrack]] = []
        if keep_video:  # subtitle tracks only make sense next to video
            for track in spec.subtitles:
                inputs += ["-i", str(track.path)]
                subs.append((next_input, track))
                next_input += 1

        maps: list[str] = []
        codecs: list[str] = []
        meta: list[str] = []
        disp: list[str] = []

        if keep_video:
            maps += ["-map", "0:v:0"]
            codecs += ["-c:v", "copy"]

        n_audio = 0
        if dub_input is not None:
            lang = to_iso639_2(spec.dub_language) if spec.dub_language else "und"
            maps += ["-map", f"{dub_input}:a:0"]
            codecs += self._audio_codec_args(out_ext, n_audio, spec.audio_bitrate)
            meta += [f"-metadata:s:a:{n_audio}", f"language={lang}"]
            meta += [f"-metadata:s:a:{n_audio}", f"title=Dubbed ({lang})"]
            n_audio += 1
        keep_original = dub_input is None or (spec.keep_original_audio and not single_track)
        if keep_original:
            maps += ["-map", "0:a:0?"]
            original = info.primary_audio
            if _can_copy_audio(original.codec if original else None, out_ext):
                codecs += [f"-c:a:{n_audio}", "copy"]
            else:
                codecs += self._audio_codec_args(out_ext, n_audio, spec.audio_bitrate)
            n_audio += 1
        disp += [
            arg
            for i in range(n_audio)
            for arg in (f"-disposition:a:{i}", "default" if i == 0 else "0")
        ]

        sub_codec = (
            "mov_text" if out_ext in _MP4_FAMILY else "webvtt" if out_ext in _WEBM else "srt"
        )
        for n, (input_idx, track) in enumerate(subs):
            maps += ["-map", f"{input_idx}:0"]
            codecs += [f"-c:s:{n}", sub_codec]
            meta += [f"-metadata:s:s:{n}", f"language={to_iso639_2(track.language)}"]
            if track.title:
                meta += [f"-metadata:s:s:{n}", f"title={track.title}"]
            disp += [f"-disposition:s:{n}", "default" if track.default else "0"]

        extra = ["-movflags", "+faststart"] if out_ext in {".mp4", ".mov", ".m4v"} else []
        spec.output.parent.mkdir(parents=True, exist_ok=True)
        self._ffmpeg(
            [*inputs, *maps, "-map_metadata", "0", *codecs, *meta, *disp, *extra, str(spec.output)]
        )
        return spec.output

    @staticmethod
    def _audio_codec_args(out_ext: str, n: int, bitrate: str) -> list[str]:
        if out_ext == ".wav":
            return [f"-c:a:{n}", "pcm_s16le"]
        if out_ext == ".mp3":
            return [f"-c:a:{n}", "libmp3lame", f"-b:a:{n}", bitrate]
        if out_ext == ".flac":
            return [f"-c:a:{n}", "flac"]
        if out_ext in {".webm", ".ogg", ".opus"}:
            return [f"-c:a:{n}", "libopus", f"-b:a:{n}", bitrate]
        return [f"-c:a:{n}", "aac", f"-b:a:{n}", bitrate]
