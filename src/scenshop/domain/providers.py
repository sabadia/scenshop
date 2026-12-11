"""Static catalog of provider capabilities.

This is data only: it lets selection, ``doctor`` and policy checks reason about
providers without importing heavy adapters. ``allows_explicit_content`` is
``False`` for every cloud provider until its usage policy has been reviewed and
recorded (see ADR 0006).
"""

from enum import StrEnum

from pydantic import BaseModel

from scenshop.domain.hardware import Accelerator


class ProviderKind(StrEnum):
    STT = "stt"
    DIARIZATION = "diarization"
    SEPARATION = "separation"
    TRANSLATION = "translation"
    TTS = "tts"
    TIME_STRETCH = "time_stretch"


class ProviderInfo(BaseModel, frozen=True):
    name: str
    kind: ProviderKind
    display: str
    local: bool
    license: str
    commercial_ok: bool = True
    accelerators: tuple[Accelerator, ...] = (Accelerator.CPU,)
    requires_keys: tuple[str, ...] = ()  # Settings field names, e.g. "groq_api_key"
    python_modules: tuple[str, ...] = ()  # importable modules that must exist
    allows_explicit_content: bool = False
    supports_cloning: bool = False
    languages: frozenset[str] | None = None  # None = broad/all
    usd_per_audio_hour: float | None = None  # cloud STT list price, for estimates only
    usd_per_1k_chars: float | None = None  # cloud TTS list price, for estimates only
    notes: str = ""


_CPU = (Accelerator.CPU,)
_CUDA_CPU = (Accelerator.CUDA, Accelerator.CPU)
_APPLE = (Accelerator.MLX, Accelerator.MPS)
_GPU_ANY = (Accelerator.CUDA, Accelerator.MPS, Accelerator.CPU)

_KOKORO_LANGS = frozenset({"en", "es", "fr", "hi", "it", "ja", "pt", "zh"})
_CHATTERBOX_LANGS = frozenset(
    [
        "ar",
        "da",
        "de",
        "el",
        "en",
        "es",
        "fi",
        "fr",
        "he",
        "hi",
        "it",
        "ja",
        "ko",
        "ms",
        "nl",
        "no",
        "pl",
        "pt",
        "ru",
        "sv",
        "sw",
        "tr",
        "zh",
    ]
)

CATALOG: tuple[ProviderInfo, ...] = (
    # --- speech to text ---
    ProviderInfo(
        name="whisperx",
        kind=ProviderKind.STT,
        display="WhisperX (large-v3-turbo + alignment)",
        local=True,
        license="BSD-2-Clause (weights MIT)",
        accelerators=_CUDA_CPU,
        python_modules=("whisperx",),
        allows_explicit_content=True,
    ),
    ProviderInfo(
        name="mlx-whisper",
        kind=ProviderKind.STT,
        display="mlx-whisper (Apple Silicon)",
        local=True,
        license="MIT",
        accelerators=_APPLE,
        python_modules=("mlx_whisper",),
        allows_explicit_content=True,
    ),
    ProviderInfo(
        name="faster-whisper",
        kind=ProviderKind.STT,
        display="faster-whisper (CTranslate2)",
        local=True,
        license="MIT",
        accelerators=_CUDA_CPU,
        python_modules=("faster_whisper",),
        allows_explicit_content=True,
    ),
    ProviderInfo(
        name="groq-whisper",
        kind=ProviderKind.STT,
        display="Groq Whisper large-v3-turbo",
        local=False,
        license="Commercial API",
        requires_keys=("groq_api_key",),
        python_modules=("httpx",),
        usd_per_audio_hour=0.04,
        notes="about $0.04/hour of audio",
    ),
    ProviderInfo(
        name="elevenlabs-scribe",
        kind=ProviderKind.STT,
        display="ElevenLabs Scribe",
        local=False,
        license="Commercial API",
        requires_keys=("elevenlabs_api_key",),
        python_modules=("httpx",),
        usd_per_audio_hour=0.20,
        notes="about $0.20/hour of audio",
    ),
    # --- diarization ---
    ProviderInfo(
        name="pyannote",
        kind=ProviderKind.DIARIZATION,
        display="pyannote community-1",
        local=True,
        license="MIT code / CC-BY-4.0 weights (gated)",
        accelerators=_GPU_ANY,
        requires_keys=("hf_token",),
        python_modules=("pyannote.audio",),
        allows_explicit_content=True,
    ),
    # --- separation ---
    ProviderInfo(
        name="audio-separator",
        kind=ProviderKind.SEPARATION,
        display="audio-separator (BS-Roformer)",
        local=True,
        license="MIT",
        accelerators=_GPU_ANY,
        python_modules=("audio_separator",),
        allows_explicit_content=True,
    ),
    # --- translation ---
    ProviderInfo(
        name="anthropic-haiku",
        kind=ProviderKind.TRANSLATION,
        display="Claude Haiku 5.5",
        local=False,
        license="Commercial API",
        requires_keys=("anthropic_api_key",),
        python_modules=("pydantic_ai",),
    ),
    ProviderInfo(
        name="gemini-flash",
        kind=ProviderKind.TRANSLATION,
        display="Gemini Flash-Lite",
        local=False,
        license="Commercial API",
        requires_keys=("google_api_key",),
        python_modules=("pydantic_ai",),
    ),
    ProviderInfo(
        name="openai-mini",
        kind=ProviderKind.TRANSLATION,
        display="OpenAI GPT mini",
        local=False,
        license="Commercial API",
        requires_keys=("openai_api_key",),
        notes="any OpenAI-compatible gateway via SCENSHOP_OPENAI_BASE_URL",
    ),
    ProviderInfo(
        name="ollama",
        kind=ProviderKind.TRANSLATION,
        display="Local LLM via Ollama",
        local=True,
        license="Depends on model",
        allows_explicit_content=True,
        notes="requires a running Ollama server",
    ),
    ProviderInfo(
        name="madlad400",
        kind=ProviderKind.TRANSLATION,
        display="MADLAD-400 (local MT)",
        local=True,
        license="Apache-2.0",
        accelerators=_CUDA_CPU,
        python_modules=("ctranslate2", "sentencepiece"),
        allows_explicit_content=True,
        notes="no refusals; plain MT without length control; needs a converted model "
        "(SCENSHOP_MADLAD_MODEL_DIR)",
    ),
    # --- text to speech ---
    ProviderInfo(
        name="kokoro",
        kind=ProviderKind.TTS,
        display="Kokoro-82M",
        local=True,
        license="Apache-2.0",
        python_modules=("kokoro_onnx",),
        allows_explicit_content=True,
        languages=_KOKORO_LANGS,
    ),
    ProviderInfo(
        name="chatterbox",
        kind=ProviderKind.TTS,
        display="Chatterbox Multilingual",
        local=True,
        license="MIT",
        accelerators=_GPU_ANY,
        python_modules=("chatterbox",),
        allows_explicit_content=True,
        supports_cloning=True,
        languages=_CHATTERBOX_LANGS,
    ),
    ProviderInfo(
        name="elevenlabs-tts",
        kind=ProviderKind.TTS,
        display="ElevenLabs Flash",
        local=False,
        license="Commercial API",
        requires_keys=("elevenlabs_api_key",),
        python_modules=("httpx",),
        supports_cloning=True,
        usd_per_1k_chars=0.04,
        notes="about $0.04 per 1K characters",
    ),
    ProviderInfo(
        name="google-chirp",
        kind=ProviderKind.TTS,
        display="Google Chirp 3 HD",
        local=False,
        license="Commercial API",
        requires_keys=("google_api_key",),
        python_modules=("httpx",),
        usd_per_1k_chars=0.03,
        notes="$30 per 1M characters",
    ),
    # --- time stretching (always available fallback: atempo) ---
    ProviderInfo(
        name="rubberband",
        kind=ProviderKind.TIME_STRETCH,
        display="Rubber Band (ffmpeg/CLI)",
        local=True,
        license="GPL (invoked as external process only)",
        allows_explicit_content=True,
    ),
    ProviderInfo(
        name="atempo",
        kind=ProviderKind.TIME_STRETCH,
        display="ffmpeg atempo",
        local=True,
        license="LGPL/GPL (ffmpeg)",
        allows_explicit_content=True,
    ),
)

BY_NAME: dict[str, ProviderInfo] = {p.name: p for p in CATALOG}


def providers_of(kind: ProviderKind) -> list[ProviderInfo]:
    return [p for p in CATALOG if p.kind == kind]
