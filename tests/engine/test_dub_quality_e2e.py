"""Real end-to-end dub quality check (opt in): real Whisper, BS-Roformer, Kokoro and ffmpeg.

    SCENSHOP_MODEL_TESTS=1 SCENSHOP_KOKORO_MODEL_DIR=/dir/with/kokoro-files \
    SCENSHOP_SEPARATION_CACHE=/dir/for/separation-weights \
        uv run --extra separation --extra local-tts --extra local-stt \
        pytest tests/engine/test_dub_quality_e2e.py

The source is a 20 s clip built here from macOS ``say`` speech over a synthetic chord, so no media
is stored. Translation is scripted (this test checks audio quality, not translation quality).
Checks: every unit was fitted without overlapping the next, sync drift p95 < 150 ms, integrated
loudness of the dub track -16 +/- 1 LUFS, background music still audible where nobody speaks, and
the Spanish dub is intelligible to a second Whisper pass.
"""

import json
import math
import os
import shutil
import subprocess
import wave
from collections.abc import Mapping
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

from scenshop.adapters.media.ffmpeg import FfmpegToolkit
from scenshop.adapters.separate.audio_separator import AudioSeparatorSeparator
from scenshop.adapters.stretch.ffmpeg_stretch import AtempoStretcher
from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.adapters.tts.kokoro import KokoroSynthesizer
from scenshop.config.settings import Settings
from scenshop.domain.dubbing import DubUnit, FitStrategy, TranslatedUnit
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.domain.jobs import ArtifactKind, ContentRating, DubRequest, OutputSelection
from scenshop.domain.language import LanguageCode
from scenshop.domain.stage_outputs import FitOutput
from scenshop.domain.stages import Stage
from scenshop.engine.cancel import CancelToken
from scenshop.engine.context import StageContext
from scenshop.engine.pipeline import PipelineEngine
from scenshop.ports.providers import Providers
from scenshop.ports.speech import ProgressFn
from tests.engine.helpers import FixedGate, ListSink

KOKORO_DIR = os.environ.get("SCENSHOP_KOKORO_MODEL_DIR")
CACHE = os.environ.get("SCENSHOP_SEPARATION_CACHE")
pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("SCENSHOP_MODEL_TESTS") != "1", reason="opt-in model tests"),
    pytest.mark.skipif(not (KOKORO_DIR and CACHE), reason="needs Kokoro and separation caches"),
    pytest.mark.skipif(shutil.which("say") is None, reason="needs macOS say"),
]
HW = HardwareProfile(
    system="X", machine="y", cpu_count=8, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="ffmpeg", ffprobe_path="ffprobe"),
)  # fmt: skip
CHORD = (220.0, 277.18, 329.63)
SENTENCES = [  # (start in the source, English line)
    (1.5, "Hello everyone. Welcome to the show."),
    (7.0, "Today we are going to talk about how dubbing works in practice."),
    (14.0, "Thank you for watching. See you next time."),
]
SPANISH = [
    "Hola a todos. Bienvenidos al programa.",
    "Hoy vamos a hablar sobre cómo funciona el doblaje en la práctica.",
    "Gracias por mirar. Nos vemos la próxima vez.",
]
DURATION = 20


class ScriptedTranslator:
    """Returns the scripted Spanish lines in order; shortening just trims at a word boundary."""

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
    return subprocess.run(args, check=True, capture_output=True, text=True)


def make_source(root: Path) -> Path:
    inputs: list[str] = []
    filters: list[str] = []
    for i, (start, line) in enumerate(SENTENCES):
        run("say", "-v", "Samantha", "-o", str(root / f"s{i}.aiff"), line)
        inputs += ["-i", str(root / f"s{i}.aiff")]
        filters.append(
            f"[{i}:a]aresample=44100,pan=stereo|c0=c0|c1=c0,adelay={int(start * 1000)}:all=1[v{i}]"
        )
    chords = "+".join(f"sin(2*PI*{f}*t)" for f in CHORD)
    n = len(SENTENCES)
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
    run(
        "ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filters) + ";" + mix,
        "-t", str(DURATION), "-ar", "44100", str(root / "audio.wav"),
    )  # fmt: skip
    video = root / "clip.mp4"
    run(
        "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=d={DURATION}:s=160x120:r=10",
        "-i", str(root / "audio.wav"), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", str(video),
    )  # fmt: skip
    return video


def integrated_lufs(path: Path) -> float:
    out = run("ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-").stderr
    summary = out[out.rindex("Summary:") :]
    return float(summary.split("I:")[1].split("LUFS")[0])


def read_wav_mono(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path)) as w:
        ch, rate = w.getnchannels(), w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float) / 32768
    return data.reshape(-1, ch).mean(axis=1), rate


def chord_share(samples: np.ndarray, rate: int) -> float:
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
    freqs = np.fft.rfftfreq(len(samples), 1 / rate)
    tonal = sum(spectrum[np.abs(freqs - f) < 3.0].sum() for f in CHORD)
    return float(tonal / max(spectrum.sum(), 1e-12))


def test_real_dub_meets_sync_loudness_and_background_targets(
    tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    video = make_source(tmp_path)
    settings = Settings(data_dir=Path(CACHE or ""), kokoro_model_dir=Path(KOKORO_DIR or ""))
    stt = FasterWhisperStt(settings=settings.model_copy(update={"stt_model": "tiny"}), hardware=HW)
    providers = Providers(
        toolkit=FfmpegToolkit(),
        stt=stt,
        separator=AudioSeparatorSeparator(settings=settings, hardware=HW),
        translator=ScriptedTranslator(),
        synthesizer=KokoroSynthesizer(settings=settings, hardware=HW),
        stretcher=AtempoStretcher(),
    )
    ctx = StageContext(
        job_id=uuid4(),
        request=DubRequest(
            input_path=video, outputs=OutputSelection(dub_audio=True), target_lang="es",
            source_lang="en", auto_confirm=True,
        ),
        media_path=video, workdir=tmp_path / "work", outdir=tmp_path / "out",
        providers=providers, sink=ListSink(), gate=FixedGate(), cancel=CancelToken(),
    )  # fmt: skip
    artifacts = PipelineEngine().run(ctx)

    fit = ctx.out(Stage.FIT, FitOutput)
    drifts = sorted(r.drift_s for r in fit.results)
    p95 = drifts[min(len(drifts) - 1, math.ceil(0.95 * len(drifts)) - 1)]
    kept = [r for r in fit.results if r.strategy is FitStrategy.KEEP_ORIGINAL]
    report = json.loads(
        next(a for a in artifacts if a.kind is ArtifactKind.REPORT).path.read_text()
    )
    print("fit:", report["fit_strategies"], "drift p95:", round(p95, 3), "units:", len(fit.results))
    assert len(fit.results) >= 2
    assert not kept, "a unit fell back to the original audio"
    assert p95 < 0.150

    dub = next(a for a in artifacts if a.kind is ArtifactKind.DUB_AUDIO).path
    lufs = integrated_lufs(dub)
    print("loudness:", lufs)
    assert -17.0 <= lufs <= -15.0

    # background preserved: the chord is still the dominant tonal content before anyone speaks
    wav = tmp_path / "dub.wav"
    run("ffmpeg", "-v", "error", "-y", "-i", str(dub), "-t", "1.2", "-ac", "1", str(wav))
    samples, rate = read_wav_mono(wav)
    share = chord_share(samples, rate)
    print("chord share before speech:", share)
    assert share > 0.2

    # intelligible: a second Whisper pass over the dub understands the Spanish
    dub16 = tmp_path / "dub16.wav"
    run("ffmpeg", "-v", "error", "-y", "-i", str(dub), "-ar", "16000", "-ac", "1", str(dub16))
    heard = " ".join(s.text for s in stt.transcribe(dub16, "es", lambda *_: None).segments).lower()
    print("heard:", heard)
    assert "hola" in heard or "bienvenidos" in heard
    assert "gracias" in heard or "vemos" in heard
