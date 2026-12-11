"""MADLAD-400 (Apache-2.0) via CTranslate2: a local, refusal-free machine-translation fallback.

It does plain sentence translation: no length budgets, no glossary, no ``shorten``. That is the
trade-off for never refusing content. Weights are not bundled or fetched from an unvetted source:
point ``SCENSHOP_MADLAD_MODEL_DIR`` (or ``SCENSHOP_MADLAD_MODEL`` for a Hugging Face repo id) at a
CTranslate2 conversion of ``google/madlad400-3b-mt``, e.g.::

    ct2-transformers-converter --model google/madlad400-3b-mt --quantization int8 \\
        --output_dir ~/models/madlad400-3b-ct2

The SentencePiece tokenizer is taken from the model directory, else from the official repo.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from scenshop.adapters._optional import import_optional
from scenshop.config.settings import Settings
from scenshop.domain.dubbing import DubUnit, TranslatedUnit
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import Accelerator, HardwareProfile
from scenshop.domain.jobs import ContentRating
from scenshop.domain.language import LanguageCode
from scenshop.ports.speech import ProgressFn

OFFICIAL_REPO = "google/madlad400-3b-mt"
BATCH = 16
INSTALL = "pip install 'scenshop[local-mt]'"
_SETUP_HINT = (
    "MADLAD-400 needs a CTranslate2 model: convert google/madlad400-3b-mt with "
    "ct2-transformers-converter and set SCENSHOP_MADLAD_MODEL_DIR"
)


class MadladTranslator:
    name = "madlad400"

    def __init__(
        self,
        *,
        settings: Settings,
        hardware: HardwareProfile,
        translator: Any = None,
        tokenizer: Any = None,
    ) -> None:
        if translator is None and not (settings.madlad_model_dir or settings.madlad_model):
            raise ProviderError(_SETUP_HINT, code=ErrorCode.PROVIDER_UNAVAILABLE)
        self._settings = settings
        self._device = "cuda" if Accelerator.CUDA in hardware.accelerators else "cpu"
        self._translator = translator
        self._tokenizer = tokenizer

    def _load(self) -> tuple[Any, Any]:
        if self._translator is not None and self._tokenizer is not None:
            return self._translator, self._tokenizer
        model_dir = self._model_dir()  # validate the configuration before importing heavy libs
        ct2 = import_optional("ctranslate2", INSTALL)
        spm = import_optional("sentencepiece", INSTALL)
        spiece = model_dir / "spiece.model"
        if not spiece.is_file():
            hub = import_optional("huggingface_hub", INSTALL)
            spiece = Path(hub.hf_hub_download(OFFICIAL_REPO, "spiece.model"))
        self._tokenizer = spm.SentencePieceProcessor(model_file=str(spiece))
        self._translator = ct2.Translator(str(model_dir), device=self._device, compute_type="auto")
        return self._translator, self._tokenizer

    def _model_dir(self) -> Path:
        configured = self._settings.madlad_model_dir
        if configured is not None:
            if not (configured / "model.bin").is_file():
                msg = "SCENSHOP_MADLAD_MODEL_DIR does not contain a CTranslate2 model (model.bin)"
                raise ProviderError(msg, code=ErrorCode.PROVIDER_UNAVAILABLE)
            return configured
        hub = import_optional("huggingface_hub", INSTALL)
        return Path(hub.snapshot_download(str(self._settings.madlad_model)))

    def translate(
        self,
        units: list[DubUnit],
        *,
        source: LanguageCode,
        target: LanguageCode,
        rating: ContentRating,
        max_chars: Mapping[int, int] | None,
        progress: ProgressFn,
        glossary: Mapping[str, str] | None = None,
    ) -> list[TranslatedUnit]:
        translator, tokenizer = self._load()
        out: list[TranslatedUnit] = []
        try:
            for start in range(0, len(units), BATCH):
                chunk = units[start : start + BATCH]
                tokens = [tokenizer.encode(f"<2{target}> {u.text}", out_type=str) for u in chunk]
                results = translator.translate_batch(
                    tokens, beam_size=4, max_decoding_length=256, repetition_penalty=1.1
                )
                for unit, result in zip(chunk, results, strict=True):
                    text = tokenizer.decode(result.hypotheses[0]).strip()
                    out.append(
                        TranslatedUnit(
                            unit_id=unit.id,
                            text=text or unit.text,
                            max_chars=(max_chars or {}).get(unit.id),
                            refused=not text,
                        )
                    )
                progress(min(start + BATCH, len(units)) / len(units), None)
        except ProviderError:
            raise
        except Exception as exc:
            msg = f"madlad400 failed ({type(exc).__name__})"
            raise ProviderError(msg, code=ErrorCode.PROVIDER_FAILED) from None
        return out

    def shorten(
        self,
        text: str,
        *,
        language: LanguageCode,
        max_chars: int,
        rating: ContentRating,
    ) -> str | None:
        return None  # plain MT cannot rewrite to a length; the sync loop falls back to stretching
