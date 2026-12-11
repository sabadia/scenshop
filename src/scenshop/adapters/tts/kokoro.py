"""Kokoro-82M (Apache-2.0) through ONNX Runtime: local, fast, no network at synthesis time.

Safe for adult jobs because nothing leaves the machine. The model files are downloaded once into
the models directory (checksum-verified); an operator can instead point ``kokoro_model_dir`` at
files they provide.
"""

import hashlib
import shutil
from pathlib import Path
from typing import Any

import httpx

from scenshop.adapters._optional import import_optional, prepare_onnxruntime
from scenshop.adapters.tts._common import alternate_genders, clean_text, write_float_wav
from scenshop.config.settings import Settings
from scenshop.domain.audio import VoiceInfo
from scenshop.domain.dubbing import SynthClip
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.language import LanguageCode
from scenshop.domain.models import ModelInfo
from scenshop.ports.speech import ProgressFn

RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
# name -> (size in bytes, sha256). The upstream release publishes no digests; these were computed
# from the release assets on 2026-12-11 (trust on first use), so later tampering is detected.
FILES: dict[str, tuple[int, str]] = {
    "kokoro-v1.0.onnx": (
        325532387,
        "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    ),
    "voices-v1.0.bin": (
        28214398,
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
}
INSTALL_HINT = "uv sync --extra local-tts"

# our language code -> (espeak language tag for the phonemizer, voice-name first letter)
LANGUAGES: dict[str, tuple[str, str]] = {
    "en": ("en-us", "a"),
    "es": ("es", "e"),
    "fr": ("fr-fr", "f"),
    "hi": ("hi", "h"),
    "it": ("it", "i"),
    "ja": ("ja", "j"),
    "pt": ("pt-br", "p"),
    "zh": ("cmn", "z"),
}
_BRITISH = "b"  # en-gb voices, also offered for English


def voice_info(name: str, language: str) -> VoiceInfo:
    gender = {"f": "female", "m": "male"}.get(name[1:2])
    return VoiceInfo(id=name, language=language, gender=gender, name=name.split("_", 1)[-1].title())


def voices_for(language: LanguageCode, available: list[str]) -> list[VoiceInfo]:
    if language not in LANGUAGES:
        return []
    letters = {LANGUAGES[language][1]} | ({_BRITISH} if language == "en" else set())
    names = sorted(n for n in available if n[:1] in letters and n[2:3] == "_")
    return alternate_genders([voice_info(n, language) for n in names])


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_model_files(
    directory: Path, *, client: httpx.Client | None = None, download: bool = True
) -> tuple[Path, Path]:
    """Return ``(model, voices)`` paths, downloading and verifying them if absent."""
    directory.mkdir(parents=True, exist_ok=True)
    paths = {name: directory / name for name in FILES}
    missing = [n for n, p in paths.items() if not p.is_file()]
    if missing and not download:
        msg = f"Kokoro files missing in {directory}: {', '.join(missing)}"
        raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
    owned = client is None
    http = client or httpx.Client(follow_redirects=True, timeout=httpx.Timeout(600.0, connect=20.0))
    try:
        for name in missing:
            size, digest = FILES[name]
            tmp = paths[name].with_suffix(paths[name].suffix + ".part")
            try:
                with http.stream("GET", f"{RELEASE}/{name}") as response:
                    response.raise_for_status()
                    with tmp.open("wb") as fh:
                        for chunk in response.iter_bytes(1024 * 1024):
                            fh.write(chunk)
            except httpx.HTTPError as exc:
                tmp.unlink(missing_ok=True)
                msg = f"could not download Kokoro model file ({type(exc).__name__})"
                raise ProviderError(
                    msg, code=ErrorCode.PROVIDER_UNAVAILABLE, retryable=True
                ) from exc
            if tmp.stat().st_size != size or _sha256(tmp) != digest:
                tmp.unlink(missing_ok=True)
                msg = f"downloaded Kokoro file '{name}' failed verification"
                raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED)
            shutil.move(tmp, paths[name])
    finally:
        if owned:
            http.close()
    return paths["kokoro-v1.0.onnx"], paths["voices-v1.0.bin"]


class KokoroSynthesizer:
    name = "kokoro"

    def __init__(self, *, settings: Settings, hardware: HardwareProfile) -> None:
        self._managed = settings.kokoro_model_dir is None
        self._dir = settings.kokoro_model_dir or settings.models_dir / "kokoro"
        self._engine: Any = None
        self._voices: list[str] = []

    # ---- model manager (ModelManaged) ----
    def models(self) -> list[ModelInfo]:
        out = []
        for name, (size, _digest) in FILES.items():
            path = self._dir / name
            out.append(
                ModelInfo(
                    provider=self.name,
                    name=name,
                    path=path,
                    installed=path.is_file(),
                    size_bytes=path.stat().st_size if path.is_file() else size,
                    managed=self._managed,
                    license="Apache-2.0",
                )
            )
        return out

    def pull(self, progress: ProgressFn) -> list[ModelInfo]:
        progress(0.0, "downloading Kokoro model files")
        ensure_model_files(self._dir)
        progress(1.0, None)
        return self.models()

    def remove(self) -> int:
        if not self._managed:
            msg = "the Kokoro files come from SCENSHOP_KOKORO_MODEL_DIR; delete them yourself"
            raise ProviderError(msg, code=ErrorCode.INVALID_REQUEST)
        freed = 0
        self._engine = None
        for info in self.models():
            if info.installed:
                freed += info.size_bytes
                info.path.unlink()
        return freed

    def _load(self) -> Any:
        if self._engine is None:
            prepare_onnxruntime()
            module = import_optional("kokoro_onnx", INSTALL_HINT)
            model, voices = ensure_model_files(self._dir)
            self._engine = module.Kokoro(str(model), str(voices))
            self._voices = list(self._engine.get_voices())
        return self._engine

    def voices(self, language: LanguageCode) -> list[VoiceInfo]:
        self._load()
        return voices_for(language, self._voices)

    def synthesize(
        self, text: str, *, voice: str, language: LanguageCode, out_path: Path, unit_id: int
    ) -> SynthClip:
        if language not in LANGUAGES:
            msg = f"Kokoro does not support '{language}'"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
        engine = self._load()
        try:
            samples, rate = engine.create(
                clean_text(text), voice=voice, lang=LANGUAGES[language][0]
            )
        except ValueError as exc:  # unknown voice and similar; never echo the text
            msg = f"Kokoro could not synthesize this unit ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from exc
        duration = write_float_wav(out_path, samples, int(rate))
        return SynthClip(
            unit_id=unit_id, path=out_path, duration_s=duration, voice=voice, provider=self.name
        )
