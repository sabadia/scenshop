"""Benchmark the real dubbing pipeline on a generated clip and write JSON + Markdown reports.

    uv run --extra separation --extra local-tts --extra local-stt python scripts/bench_dub.py \
        --out docs/benchmarks --label m2-pro --kokoro-dir /path/with/kokoro-files

The 20 s source is synthesised here (English speech from Kokoro over a synthetic chord), so it
runs on any OS and nothing is stored in the repository. Translation is scripted: this measures
audio quality, speed and sync, not translation quality. Models download on first use.

Metrics: sync drift p95 / max (fit stage), integrated loudness of the dub track (target
-16 LUFS), background preserved (chord share before any speech), round-trip WER (a second Whisper
pass over the dub versus the script), source transcription WER (through separation), real-time
factor, and per-stage seconds.
"""

import argparse
import json
import platform
import subprocess
import sys
import time
import wave
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import numpy as np

from scenshop import __version__
from scenshop.adapters.media.ffmpeg import FfmpegToolkit
from scenshop.adapters.separate.audio_separator import AudioSeparatorSeparator
from scenshop.adapters.stretch.ffmpeg_stretch import AtempoStretcher
from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.adapters.tts.kokoro import KokoroSynthesizer
from scenshop.config.settings import Settings
from scenshop.domain.dubbing import DubUnit, FitStrategy, TranslatedUnit
from scenshop.domain.jobs import ArtifactKind, ContentRating, DubRequest, OutputSelection
from scenshop.domain.language import LanguageCode
from scenshop.domain.stage_outputs import FitOutput
from scenshop.domain.stages import Stage
from scenshop.engine.cancel import CancelToken
from scenshop.engine.context import StageContext
from scenshop.engine.pipeline import PipelineEngine
from scenshop.eval.metrics import percentile, tonal_share, wer
from scenshop.hardware.probe import probe_hardware
from scenshop.ports.providers import Providers
from scenshop.ports.speech import ProgressFn

DURATION = 20
CHORD = (220.0, 277.18, 329.63)
ENGLISH = [  # (start in the source, line)
    (1.5, "Hello everyone. Welcome to the show."),
    (7.0, "Today we are going to talk about how dubbing works in practice."),
    (14.0, "Thank you for watching. See you next time."),
]
SPANISH = [
    "Hola a todos. Bienvenidos al programa.",
    "Hoy vamos a hablar sobre cómo funciona el doblaje en la práctica.",
    "Gracias por mirar. Nos vemos la próxima vez.",
]


class ScriptedTranslator:
    name = "scripted"

    def translate(
        self, units: list[DubUnit], *, source: LanguageCode, target: LanguageCode,
        rating: ContentRating, max_chars: Mapping[int, int] | None, progress: ProgressFn,
        glossary: Mapping[str, str] | None = None,
    ) -> list[TranslatedUnit]:  # fmt: skip
        return [
            TranslatedUnit(unit_id=u.id, text=SPANISH[i % len(SPANISH)])
            for i, u in enumerate(units)
        ]

    def shorten(
        self, text: str, *, language: LanguageCode, max_chars: int, rating: ContentRating
    ) -> str | None:
        return text[:max_chars].rsplit(" ", 1)[0] or None


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=True, capture_output=True, text=True)  # noqa: S603


def build_source(root: Path, synth: KokoroSynthesizer) -> Path:
    voice = synth.voices("en")[0].id
    inputs: list[str] = []
    filters: list[str] = []
    for i, (start, line) in enumerate(ENGLISH):
        wav = root / f"s{i}.wav"
        synth.synthesize(line, voice=voice, language="en", out_path=wav, unit_id=i)
        inputs += ["-i", str(wav)]
        filters.append(
            f"[{i}:a]aresample=44100,pan=stereo|c0=c0|c1=c0,adelay={int(start * 1000)}:all=1[v{i}]"
        )
    n = len(ENGLISH)
    chords = "+".join(f"sin(2*PI*{f}*t)" for f in CHORD)
    inputs += [
        "-f",
        "lavfi",
        "-i",
        f"aevalsrc='0.08*({chords})|0.08*({chords})':d={DURATION}:s=44100",
    ]
    mix = (
        "".join(f"[v{i}]" for i in range(n))
        + f"[{n}:a]amix=inputs={n + 1}:normalize=0:duration=longest"
    )
    run("ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filters) + ";" + mix,
        "-t", str(DURATION), "-ar", "44100", str(root / "audio.wav"))  # fmt: skip
    video = root / "clip.mp4"
    run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=d={DURATION}:s=160x120:r=10",
        "-i", str(root / "audio.wav"), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(video))  # fmt: skip
    return video


def integrated_lufs(path: Path) -> float:
    out = run("ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-").stderr
    return float(out[out.rindex("Summary:") :].split("I:")[1].split("LUFS")[0])


def mono_samples(path: Path, seconds: float) -> tuple[np.ndarray, int]:
    wav = path.with_suffix(".head.wav")
    run("ffmpeg", "-v", "error", "-y", "-i", str(path), "-t", str(seconds), "-ac", "1", str(wav))
    with wave.open(str(wav)) as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float) / 32768
    return data, rate


def to_16k(src: Path, dst: Path) -> Path:
    run("ffmpeg", "-v", "error", "-y", "-i", str(src), "-ar", "16000", "-ac", "1", str(dst))
    return dst


def transcript_text(stt: FasterWhisperStt, audio: Path, language: str) -> str:
    return " ".join(s.text for s in stt.transcribe(audio, language, lambda *_: None).segments)


def render_markdown(data: dict) -> str:  # type: ignore[type-arg]
    m, hw = data["metrics"], data["hardware"]
    accelerators = ", ".join(hw["accelerators"])
    stages = "\n".join(f"| {k} | {v:.1f} |" for k, v in data["stage_seconds"].items())
    return f"""# Benchmark: {data["label"]}

Run {data["date"]} with scenshop {data["version"]}
({hw["system"]} {hw["machine"]}, {hw["cpu_count"]} CPUs, accelerators: {accelerators}).
Whisper model `{data["stt_model"]}`, Kokoro TTS, BS-Roformer separation, `atempo` stretching.
A {DURATION} s generated clip, English to Spanish, scripted translation (audio quality and
speed only).

| Metric | Value | Target |
|---|---|---|
| Sync drift p95 | {m["drift_p95_s"] * 1000:.0f} ms | < 150 ms |
| Sync drift max | {m["drift_max_s"] * 1000:.0f} ms | |
| Dub loudness | {m["loudness_lufs"]:.1f} LUFS | -16 +/- 1 |
| Background kept (chord share before speech) | {m["background_chord_share"]:.1%} | > 20% |
| Dub round-trip WER (Whisper vs script) | {m["dub_roundtrip_wer"]:.1%} | informational |
| Source WER through separation | {m["source_wer"]:.1%} | informational |
| Units kept as original audio | {m["units_kept_original"]} | 0 |
| Wall time | {m["wall_s"]:.1f} s | |
| Real-time factor | {m["rtf"]:.2f}x | lower is faster |

Fit strategies: {json.dumps(data["fit_strategies"])}

| Stage | Seconds |
|---|---|
{stages}
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--kokoro-dir", type=Path, default=None)
    parser.add_argument("--data-dir", type=Path, default=None, help="where models are cached")
    parser.add_argument("--stt-model", default="small")
    args = parser.parse_args()

    settings = Settings(
        **({"data_dir": args.data_dir} if args.data_dir else {}),
        **({"kokoro_model_dir": args.kokoro_dir} if args.kokoro_dir else {}),
        stt_model=args.stt_model,
    )
    hardware = probe_hardware()
    work = Path(settings.data_dir) / "bench" / uuid4().hex[:8]
    work.mkdir(parents=True, exist_ok=True)
    synth = KokoroSynthesizer(settings=settings, hardware=hardware)
    stt = FasterWhisperStt(settings=settings, hardware=hardware)
    video = build_source(work, synth)
    providers = Providers(
        toolkit=FfmpegToolkit(), stt=stt,
        separator=AudioSeparatorSeparator(settings=settings, hardware=hardware),
        translator=ScriptedTranslator(), synthesizer=synth, stretcher=AtempoStretcher(),
    )  # fmt: skip

    class Sink:
        def emit(self, event: object) -> None: ...

    class Gate:
        def confirm(self, detection, cost):
            return detection.language

    ctx = StageContext(
        job_id=uuid4(),
        request=DubRequest(
            input_path=video, outputs=OutputSelection(dub_audio=True), target_lang="es",
            source_lang="en", auto_confirm=True,
        ),
        media_path=video, workdir=work / "job", outdir=work / "out", providers=providers,
        sink=Sink(), gate=Gate(), cancel=CancelToken(),
    )  # type: ignore[arg-type]  # fmt: skip
    started = time.perf_counter()
    artifacts = PipelineEngine().run(ctx)
    wall = time.perf_counter() - started

    fit = ctx.out(Stage.FIT, FitOutput)
    drifts = [r.drift_s for r in fit.results]
    report = json.loads(
        next(a for a in artifacts if a.kind is ArtifactKind.REPORT).path.read_text()
    )
    dub = next(a for a in artifacts if a.kind is ArtifactKind.DUB_AUDIO).path
    head, rate = mono_samples(dub, ENGLISH[0][0] - 0.3)
    dub_text = transcript_text(stt, to_16k(dub, work / "dub16.wav"), "es")
    source_text = transcript_text(stt, to_16k(video, work / "src16.wav"), "en")
    data = {
        "label": args.label,
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "version": __version__,
        "python": platform.python_version(),
        "stt_model": args.stt_model,
        "hardware": {
            "system": hardware.system,
            "machine": hardware.machine,
            "cpu_count": hardware.cpu_count,
            "accelerators": [a.value for a in hardware.accelerators],
        },
        "metrics": {
            "drift_p95_s": percentile(drifts, 95),
            "drift_max_s": max(drifts, default=0.0),
            "loudness_lufs": integrated_lufs(dub),
            "background_chord_share": tonal_share(head, rate, CHORD),
            "dub_roundtrip_wer": wer(" ".join(SPANISH[: report["units"]]), dub_text),
            "source_wer": wer(" ".join(t for _, t in ENGLISH), source_text),
            "units_kept_original": sum(
                r.strategy is FitStrategy.KEEP_ORIGINAL for r in fit.results
            ),
            "wall_s": wall,
            "rtf": wall / DURATION,
        },
        "fit_strategies": report["fit_strategies"],
        "stage_seconds": report["stage_seconds"],
    }
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{args.label}.json").write_text(json.dumps(data, indent=2) + "\n")
    (args.out / f"{args.label}.md").write_text(render_markdown(data))
    print(render_markdown(data))
    m = data["metrics"]
    failed = (
        m["drift_p95_s"] >= 0.15 or not -17 <= m["loudness_lufs"] <= -15
        or m["background_chord_share"] <= 0.2 or m["units_kept_original"] > 0
    )  # fmt: skip
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
