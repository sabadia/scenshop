"""Language identification on speech-only clips (shared by the pipeline and ``inspect``)."""

from pathlib import Path

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.language import LanguageDetection
from scenshop.ports.speech import ProgressFn, SpeechToText
from scenshop.speech.aggregate import aggregate_detections
from scenshop.speech.windows import load_pcm16, pick_detection_windows, speech_windows, write_clip


def detect_language(
    stt: SpeechToText, audio: Path, work_dir: Path, *, progress: ProgressFn | None = None
) -> LanguageDetection:
    """Identify the language on up to three speech-only clips and combine the verdicts."""
    samples, rate = load_pcm16(audio)
    windows = speech_windows(samples, rate)
    clips = pick_detection_windows(windows, len(samples) / rate)
    results: list[tuple[LanguageDetection, float]] = []
    for i, window in enumerate(clips):
        clip = write_clip(samples, rate, window, work_dir / f"clip{i}.wav")
        results.append((stt.detect_language(clip), window.duration))
        if progress:
            progress((i + 1) / len(clips), None)
    if not results:
        msg = "the audio is empty"
        raise ScenshopError(msg, code=ErrorCode.LANGUAGE_NOT_DETECTED)
    detection = aggregate_detections(results, provider=stt.name)
    if not windows:  # fell back to an arbitrary clip: report that no speech was found
        detection = detection.model_copy(update={"speech_seconds": 0.0})
    return detection
