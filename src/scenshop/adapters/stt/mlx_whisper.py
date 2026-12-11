"""mlx-whisper adapter for Apple Silicon (Metal)."""

from pathlib import Path
from typing import Any

from scenshop.adapters._optional import import_optional
from scenshop.adapters.stt._common import (
    detection_from_probs,
    get,
    make_segment,
    make_word,
)
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.language import LanguageCode, LanguageDetection, language_from_name
from scenshop.domain.transcript import Transcript
from scenshop.ports.speech import ProgressFn

DEFAULT_REPO = "mlx-community/whisper-large-v3-turbo"


class MlxWhisperStt:
    name = "mlx-whisper"

    def __init__(
        self,
        *,
        settings: Settings,
        hardware: HardwareProfile,
        module: Any = None,
    ) -> None:
        self._repo = settings.stt_model or DEFAULT_REPO
        self._module = module
        self._model: Any = None

    def _mlx(self) -> Any:
        if self._module is None:
            self._module = import_optional("mlx_whisper", "pip install 'scenshop[mlx]'")
        return self._module

    def detect_language(self, audio: Path) -> LanguageDetection:
        self._mlx()  # raises a clear error when the extra is missing
        try:
            hint = "pip install 'scenshop[mlx]'"
            mx = import_optional("mlx.core", hint)
            mlx_audio = import_optional("mlx_whisper.audio", hint)
            load_models = import_optional("mlx_whisper.load_models", hint)

            if self._model is None:
                self._model = load_models.load_model(self._repo)
            mel = mlx_audio.log_mel_spectrogram(
                str(audio), n_mels=self._model.dims.n_mels, padding=mlx_audio.N_SAMPLES
            )
            window = mlx_audio.pad_or_trim(mel[: mlx_audio.N_FRAMES], mlx_audio.N_FRAMES, axis=-2)
            _, probs = self._model.detect_language(window.astype(mx.float32))
            if isinstance(probs, list):  # batched form
                probs = probs[0]
        except Exception as exc:
            msg = f"mlx-whisper language detection failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        return detection_from_probs(
            ((k, float(v)) for k, v in probs.items()),
            provider=self.name,
            speech_seconds=0.0,
            normalize=language_from_name,
        )

    def transcribe(
        self, audio: Path, language: LanguageCode | None, progress: ProgressFn
    ) -> Transcript:
        mlx_whisper = self._mlx()
        progress(0.02, "loading model")
        try:
            result = mlx_whisper.transcribe(
                str(audio),
                path_or_hf_repo=self._repo,
                language=language,
                word_timestamps=True,
                condition_on_previous_text=False,
                verbose=None,
            )
        except Exception as exc:
            msg = f"mlx-whisper failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        segments = []
        for i, seg in enumerate(get(result, "segments", [])):
            words = [
                make_word(
                    get(w, "word", ""),
                    get(w, "start", 0.0),
                    get(w, "end", 0.0),
                    get(w, "probability"),
                )
                for w in get(seg, "words", None) or []
            ]
            segments.append(
                make_segment(
                    i,
                    get(seg, "start", 0.0),
                    get(seg, "end", 0.0),
                    get(seg, "text", ""),
                    words,
                    avg_logprob=get(seg, "avg_logprob"),
                    no_speech_prob=get(seg, "no_speech_prob"),
                    compression_ratio=get(seg, "compression_ratio"),
                )
            )
        progress(1.0, None)
        detected = language_from_name(str(get(result, "language", language or "")))
        return Transcript(
            language=language or detected or "en", segments=segments, provider=self.name
        )
