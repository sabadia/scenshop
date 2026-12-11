"""Vocal / background split with ``audio-separator`` (MIT) running a BS-Roformer model.

Local only, so it is safe for adult jobs. Model weights are fetched by the library on first use
into the models directory.
"""

import logging
import tempfile
from pathlib import Path
from typing import Any

from scenshop.adapters._optional import import_optional, prepare_onnxruntime
from scenshop.config.settings import Settings
from scenshop.domain.audio import SeparationResult
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.models import ModelInfo
from scenshop.ports.speech import ProgressFn

MODEL = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
INSTALL_HINT = "uv sync --extra separation"
VOCALS, BACKGROUND = "vocals", "background"


def resolve_stem(returned: list[str], name: str, out_dir: Path) -> Path | None:
    """The library returns names that may be relative to the output directory."""
    for item in returned:
        candidate = Path(item)
        if candidate.stem != name:
            continue
        # the library writes into output_dir, so prefer that over a same-named file in the cwd
        options = [candidate] if candidate.is_absolute() else [out_dir / candidate.name, candidate]
        for path in options:
            if path.is_file():
                return path
    return None


class AudioSeparatorSeparator:
    name = "audio-separator"

    def __init__(self, *, settings: Settings, hardware: HardwareProfile) -> None:
        self._model = settings.separation_model or MODEL
        self._model_dir = settings.models_dir / "separation"

    # ---- model manager (ModelManaged) ----
    def _files(self) -> list[Path]:
        stem = Path(self._model).stem
        if not self._model_dir.is_dir():
            return []
        return sorted(p for p in self._model_dir.iterdir() if p.is_file() and p.stem == stem)

    def models(self) -> list[ModelInfo]:
        files = self._files()
        weights = self._model_dir / self._model
        return [
            ModelInfo(
                provider=self.name,
                name=self._model,
                path=weights,
                installed=weights.is_file(),
                size_bytes=sum(f.stat().st_size for f in files),
                license="MIT",
            )
        ]

    def pull(self, progress: ProgressFn) -> list[ModelInfo]:
        progress(0.0, "downloading the separation model")
        with tempfile.TemporaryDirectory() as scratch:
            self._engine(Path(scratch))  # loading a model downloads it when it is missing
        progress(1.0, None)
        return self.models()

    def remove(self) -> int:
        freed = 0
        for f in self._files():
            freed += f.stat().st_size
            f.unlink()
        return freed

    def _engine(self, out_dir: Path) -> Any:
        prepare_onnxruntime()
        module = import_optional("audio_separator.separator", INSTALL_HINT)
        self._model_dir.mkdir(parents=True, exist_ok=True)
        engine = module.Separator(
            model_file_dir=str(self._model_dir),
            output_dir=str(out_dir),
            output_format="WAV",
            log_level=logging.WARNING,
        )
        engine.load_model(model_filename=self._model)
        return engine

    def separate(self, audio: Path, out_dir: Path, progress: ProgressFn) -> SeparationResult:
        out_dir.mkdir(parents=True, exist_ok=True)
        progress(0.0, "loading separation model")
        engine = self._engine(out_dir)
        progress(0.1, "separating vocals from background")
        try:
            returned = engine.separate(str(audio), {"Vocals": VOCALS, "Instrumental": BACKGROUND})
        except Exception as exc:  # the library raises its own and generic errors; keep text out
            msg = f"audio-separator failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        vocals = resolve_stem([str(r) for r in returned], VOCALS, out_dir)
        background = resolve_stem([str(r) for r in returned], BACKGROUND, out_dir)
        if vocals is None or background is None:
            msg = "audio-separator did not produce both a vocals and a background stem"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
        progress(1.0, None)
        return SeparationResult(vocals=vocals, background=background)
