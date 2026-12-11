"""WhisperX adapter (NVIDIA CUDA): batched faster-whisper plus wav2vec2 forced alignment."""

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
from scenshop.domain.hardware import Accelerator, HardwareProfile
from scenshop.domain.language import LanguageCode, LanguageDetection, language_from_name
from scenshop.domain.transcript import Transcript
from scenshop.ports.speech import ProgressFn

BATCH_SIZE = 16
_DETECT_SECONDS = 30


class WhisperxStt:
    name = "whisperx"

    def __init__(
        self,
        *,
        settings: Settings,
        hardware: HardwareProfile,
        module: Any = None,
    ) -> None:
        cuda = Accelerator.CUDA in hardware.accelerators
        self._device = "cuda" if cuda else "cpu"
        self._compute_type = "float16" if cuda else "int8"
        self._model_name = settings.stt_model or "large-v3-turbo"
        self._root = str(settings.models_dir / "whisper")
        self._module = module
        self._model: Any = None

    def _wx(self) -> Any:
        if self._module is None:
            self._module = import_optional("whisperx", "pip install whisperx (CUDA hosts)")
        return self._module

    def _get_model(self) -> Any:
        if self._model is None:
            self._model = self._wx().load_model(
                self._model_name,
                self._device,
                compute_type=self._compute_type,
                download_root=self._root,
            )
        return self._model

    def detect_language(self, audio: Path) -> LanguageDetection:
        wx = self._wx()
        try:
            samples = wx.load_audio(str(audio))[: 16000 * _DETECT_SECONDS]
            # the pipeline wraps a faster-whisper model, which exposes the probabilities
            _lang, _prob, all_probs = self._get_model().model.detect_language(audio=samples)
        except Exception as exc:
            msg = f"whisperx language detection failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        return detection_from_probs(
            all_probs,
            provider=self.name,
            speech_seconds=len(samples) / 16000,
            normalize=language_from_name,
        )

    def transcribe(
        self, audio: Path, language: LanguageCode | None, progress: ProgressFn
    ) -> Transcript:
        wx = self._wx()
        try:
            samples = wx.load_audio(str(audio))
            progress(0.05, "transcribing")
            result = self._get_model().transcribe(samples, batch_size=BATCH_SIZE, language=language)
            progress(0.6, "aligning")
            detected = result.get("language") or language
            align_model, metadata = wx.load_align_model(language_code=detected, device=self._device)
            aligned = wx.align(
                result["segments"], align_model, metadata, samples, self._device,
                return_char_alignments=False,
            )  # fmt: skip
        except ProviderError:
            raise
        except Exception as exc:
            msg = f"whisperx failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        segments = []
        for i, seg in enumerate(get(aligned, "segments", [])):
            words = [
                make_word(
                    get(w, "word", ""), get(w, "start", 0.0), get(w, "end", 0.0), get(w, "score")
                )
                for w in get(seg, "words", None) or []
                if get(w, "start") is not None  # unaligned tokens (numerals) carry no times
            ]
            segments.append(
                make_segment(
                    i,
                    get(seg, "start", 0.0),
                    get(seg, "end", 0.0),
                    get(seg, "text", ""),
                    words,
                    avg_logprob=get(seg, "avg_logprob"),
                )
            )
        progress(1.0, None)
        code = language_from_name(str(detected or ""))
        return Transcript(language=language or code or "en", segments=segments, provider=self.name)
