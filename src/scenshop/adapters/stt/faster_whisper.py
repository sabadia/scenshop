"""faster-whisper (CTranslate2) adapter: CPU int8 and NVIDIA CUDA float16."""

from collections.abc import Callable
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
from scenshop.domain.models import ModelInfo
from scenshop.domain.transcript import Transcript
from scenshop.ports.speech import ProgressFn
from scenshop.speech.windows import load_pcm16

Loader = Callable[[str, str, str, str], Any]
"""``(model, device, compute_type, download_root) -> WhisperModel``"""

_DETECT_SECONDS = 30
_RATE = 16000


def _load_model(model: str, device: str, compute_type: str, download_root: str) -> Any:
    module = import_optional("faster_whisper", "pip install 'scenshop[local-stt]'")
    return module.WhisperModel(
        model, device=device, compute_type=compute_type, download_root=download_root
    )


def default_model(hardware: HardwareProfile) -> str:
    return "large-v3-turbo" if Accelerator.CUDA in hardware.accelerators else "small"


class FasterWhisperStt:
    name = "faster-whisper"

    def __init__(
        self, *, settings: Settings, hardware: HardwareProfile, loader: Loader | None = None
    ) -> None:
        cuda = Accelerator.CUDA in hardware.accelerators
        self._model_name = settings.stt_model or default_model(hardware)
        self._device = "cuda" if cuda else "cpu"
        self._compute_type = "float16" if cuda else "int8"
        self._root = str(settings.models_dir / "whisper")
        self._loader = loader or _load_model
        self._model: Any = None

    # ---- model manager (ModelManaged) ----
    def _cached(self) -> Path | None:
        """Directory of the snapshot in the cache, or ``None`` when not downloaded."""
        module = import_optional("faster_whisper.utils", "uv sync --extra local-stt")
        try:
            return Path(
                module.download_model(self._model_name, local_files_only=True, cache_dir=self._root)
            )
        except Exception:  # not cached (the library raises several types), or an invalid name
            return None

    def models(self) -> list[ModelInfo]:
        found = self._cached()
        root = Path(self._root)
        revision = self._revision(found) if found else None
        size = revision.size_on_disk if revision is not None else 0
        return [
            ModelInfo(
                provider=self.name,
                name=self._model_name,
                path=found or root,
                installed=found is not None,
                size_bytes=size,
                license="MIT",
            )
        ]

    def pull(self, progress: ProgressFn) -> list[ModelInfo]:
        module = import_optional("faster_whisper.utils", "uv sync --extra local-stt")
        progress(0.0, f"downloading Whisper '{self._model_name}'")
        try:
            module.download_model(self._model_name, cache_dir=self._root)
        except Exception as exc:  # network, disk, or an invalid size name; keep text out
            msg = f"could not download Whisper '{self._model_name}' ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE, retryable=True) from exc
        progress(1.0, None)
        return self.models()

    def _revision(self, snapshot: Path) -> Any:
        """The cache entry for ``snapshot``. Weights can live in a blob store shared by every
        repo, outside the repo folder, so sizes and deletion go through huggingface_hub."""
        hub = import_optional("huggingface_hub", "uv sync --extra local-stt")
        wanted = snapshot.resolve()
        for repo in hub.scan_cache_dir(cache_dir=self._root).repos:
            for revision in repo.revisions:
                if Path(revision.snapshot_path).resolve() == wanted:
                    return revision
        return None

    def remove(self) -> int:
        found = self._cached()
        if found is None:
            return 0
        revision = self._revision(found)
        if revision is None:  # cached but not in the managed cache: not ours to delete
            msg = "the Whisper files are not in scenshop's model cache; refusing to delete"
            raise ProviderError(msg, code=ErrorCode.INVALID_REQUEST)
        hub = import_optional("huggingface_hub", "uv sync --extra local-stt")
        strategy = hub.scan_cache_dir(cache_dir=self._root).delete_revisions(revision.commit_hash)
        freed = int(strategy.expected_freed_size)
        self._model = None
        strategy.execute()
        return freed

    def _get(self) -> Any:
        if self._model is None:
            self._model = self._loader(
                self._model_name, self._device, self._compute_type, self._root
            )
        return self._model

    def detect_language(self, audio: Path) -> LanguageDetection:
        samples, rate = load_pcm16(audio)
        clip = samples[: rate * _DETECT_SECONDS]
        _lang, _prob, all_probs = self._get().detect_language(audio=clip)
        return detection_from_probs(
            all_probs,
            provider=self.name,
            speech_seconds=len(clip) / rate,
            normalize=language_from_name,
        )

    def transcribe(
        self, audio: Path, language: LanguageCode | None, progress: ProgressFn
    ) -> Transcript:
        samples, rate = load_pcm16(audio)
        if rate != _RATE:
            msg = f"expected {_RATE} Hz audio, got {rate} Hz"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        try:
            # Passing the waveform (not a path) keeps faster-whisper away from PyAV decoding,
            # whose newer releases are incompatible with faster-whisper's decode_audio.
            segments, info = self._get().transcribe(
                samples,
                language=language,
                word_timestamps=True,
                vad_filter=True,
                vad_parameters={"min_silence_duration_ms": 500},
                beam_size=5,
                condition_on_previous_text=False,
            )
            duration = float(get(info, "duration", 0.0)) or 1.0
            out = []
            for i, seg in enumerate(segments):  # lazy generator: decoding happens here
                words = [
                    make_word(w.word, w.start, w.end, w.probability) for w in (seg.words or [])
                ]
                out.append(
                    make_segment(
                        i,
                        seg.start,
                        seg.end,
                        seg.text,
                        words,
                        avg_logprob=seg.avg_logprob,
                        no_speech_prob=seg.no_speech_prob,
                        compression_ratio=seg.compression_ratio,
                    )
                )
                progress(min(seg.end / duration, 1.0), None)
        except ProviderError:
            raise
        except Exception as exc:
            msg = f"faster-whisper failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        detected = language_from_name(str(get(info, "language", language or "")))
        return Transcript(language=language or detected or "en", segments=out, provider=self.name)
