"""Unified configuration.

Precedence (highest first): constructor overrides (CLI flags / request) >
environment (``SCENSHOP_*``, nested with ``__``) > ``.env`` > user ``config.toml``
> defaults. Provider keys also accept their conventional names
(``GROQ_API_KEY``, ``ANTHROPIC_API_KEY``, ...).
"""

import os
from pathlib import Path
from typing import Any

from platformdirs import user_config_path, user_data_path
from pydantic import AliasChoices, BaseModel, Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

from scenshop.domain.jobs import ContentRating, Profile, ProviderOverrides

APP_NAME = "scenshop"
CONFIG_FILE_ENV = "SCENSHOP_CONFIG_FILE"

KEY_FIELDS = (
    "groq_api_key",
    "anthropic_api_key",
    "google_api_key",
    "openai_api_key",
    "elevenlabs_api_key",
    "hf_token",
    "logfire_token",
)


def default_config_file() -> Path:
    override = os.environ.get(CONFIG_FILE_ENV)
    return Path(override) if override else user_config_path(APP_NAME) / "config.toml"


class ApiSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    api_key: SecretStr | None = None
    cors_origins: list[str] = []
    allow_local_paths: bool = False
    local_path_roots: list[Path] = Field(
        default_factory=list,
        description="When set, registered local files must live under one of these folders.",
    )
    max_upload_mb: int = Field(default=8192, gt=0)

    @property
    def is_loopback(self) -> bool:
        return self.host in {"127.0.0.1", "::1", "localhost"}


class LoggingSettings(BaseModel):
    level: str = "INFO"
    json_file: bool = True
    file_max_mb: int = Field(default=5, gt=0)
    file_backups: int = Field(default=5, ge=0)
    logfire_enabled: bool = True


class RetentionSettings(BaseModel):
    days: int | None = Field(default=7, ge=0)  # None keeps everything
    delete_media_on_success: bool = False


class JobSettings(BaseModel):
    max_concurrent_jobs: int = Field(default=1, ge=1)


class ContentSettings(BaseModel):
    default_rating: ContentRating = ContentRating.GENERAL
    # Cloud providers the operator has reviewed and explicitly permits for adult jobs.
    adult_allowed_cloud_providers: list[str] = []


def _key(*names: str) -> Any:
    return Field(default=None, validation_alias=AliasChoices(*names))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SCENSHOP_",
        env_nested_delimiter="__",
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    environment: str = "local"
    profile: Profile = Profile.HYBRID
    data_dir: Path = Field(default_factory=lambda: user_data_path(APP_NAME))
    providers: ProviderOverrides = ProviderOverrides()
    api: ApiSettings = ApiSettings()
    logging: LoggingSettings = LoggingSettings()
    retention: RetentionSettings = RetentionSettings()
    jobs: JobSettings = JobSettings()
    content: ContentSettings = ContentSettings()
    stt_model: str | None = None  # override the hardware-based Whisper model choice
    fake_providers: bool = False  # deterministic test doubles instead of real providers
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen3:8b"
    anthropic_model: str | None = None  # override the default Claude translation model
    google_model: str | None = None
    openai_model: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"  # any OpenAI-compatible gateway
    madlad_model_dir: Path | None = None  # CTranslate2-converted MADLAD-400 directory
    diarization_model: str | None = None  # Hugging Face pipeline id (default: pyannote community-1)
    separation_model: str | None = None  # audio-separator model file name (default: BS-Roformer)
    kokoro_model_dir: Path | None = None  # directory holding kokoro-v1.0.onnx + voices-v1.0.bin
    madlad_model: str | None = None  # or a Hugging Face repo id holding one

    groq_api_key: SecretStr | None = _key("SCENSHOP_GROQ_API_KEY", "GROQ_API_KEY")
    anthropic_api_key: SecretStr | None = _key("SCENSHOP_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY")
    google_api_key: SecretStr | None = _key("SCENSHOP_GOOGLE_API_KEY", "GOOGLE_API_KEY")
    openai_api_key: SecretStr | None = _key("SCENSHOP_OPENAI_API_KEY", "OPENAI_API_KEY")
    elevenlabs_api_key: SecretStr | None = _key("SCENSHOP_ELEVENLABS_API_KEY", "ELEVENLABS_API_KEY")
    hf_token: SecretStr | None = _key("SCENSHOP_HF_TOKEN", "HF_TOKEN")
    logfire_token: SecretStr | None = _key("SCENSHOP_LOGFIRE_TOKEN", "LOGFIRE_TOKEN")

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        toml = TomlConfigSettingsSource(settings_cls, toml_file=default_config_file())
        return (init_settings, env_settings, dotenv_settings, toml, file_secret_settings)

    # ---- derived paths -------------------------------------------------
    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scenshop.db"

    def ensure_dirs(self) -> None:
        # Media, transcripts and cloning audit logs live here: new folders are owner-only.
        # Existing folders keep their permissions, because the user may have pointed us at them.
        for d in (self.data_dir, self.jobs_dir, self.media_dir, self.models_dir, self.logs_dir):
            d.mkdir(parents=True, exist_ok=True, mode=0o700)

    # ---- secrets -------------------------------------------------------
    def secret(self, field: str) -> str | None:
        value = getattr(self, field, None)
        return value.get_secret_value() if isinstance(value, SecretStr) else None

    def has_key(self, field: str) -> bool:
        return bool(self.secret(field))

    def configured_keys(self) -> set[str]:
        return {f for f in KEY_FIELDS if self.has_key(f)}

    def redacted(self) -> dict[str, Any]:
        """Settings as plain data with every secret masked; safe to print or return."""
        data = self.model_dump(mode="json")
        for name in KEY_FIELDS:
            data[name] = "***set***" if self.has_key(name) else None
        if data["api"].get("api_key"):
            data["api"]["api_key"] = "***set***"
        data["data_dir"] = str(self.data_dir)
        return data


def load_settings(**overrides: Any) -> Settings:
    return Settings(**overrides)
