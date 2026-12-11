from pathlib import Path

import pytest

from scenshop.config.settings import Settings
from scenshop.domain.jobs import ContentRating, Profile


def test_defaults(tmp_path: Path) -> None:
    s = Settings()
    assert s.profile == Profile.HYBRID
    assert s.api.host == "127.0.0.1"
    assert s.api.is_loopback
    assert s.content.default_rating == ContentRating.GENERAL
    assert s.data_dir == tmp_path / "data"
    assert s.db_path == tmp_path / "data" / "scenshop.db"


def test_nested_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_API__PORT", "9100")
    monkeypatch.setenv("SCENSHOP_PROFILE", "local")
    monkeypatch.setenv("SCENSHOP_PROVIDERS__TTS", "kokoro")
    s = Settings()
    assert s.api.port == 9100
    assert s.profile == Profile.LOCAL
    assert s.providers.tts == "kokoro"


def test_provider_keys_accept_conventional_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_" + "a" * 20)
    monkeypatch.setenv("SCENSHOP_ELEVENLABS_API_KEY", "el-key")
    s = Settings()
    assert s.has_key("groq_api_key")
    assert s.secret("elevenlabs_api_key") == "el-key"
    assert s.configured_keys() == {"groq_api_key", "elevenlabs_api_key"}
    assert not s.has_key("hf_token")


def test_secrets_never_leak_in_repr_or_redacted_dump(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "sk-supersecretvalue1234567890"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    monkeypatch.setenv("SCENSHOP_API__API_KEY", "server-secret")
    s = Settings()
    assert secret not in repr(s)
    assert secret not in str(s.redacted())
    assert "server-secret" not in str(s.redacted())
    assert s.redacted()["openai_api_key"] == "***set***"
    assert s.redacted()["api"]["api_key"] == "***set***"


def test_toml_file_and_env_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        'profile = "cloud"\n[api]\nport = 7000\n[retention]\ndays = 3\n'
        '[content]\nadult_allowed_cloud_providers = ["groq-whisper"]\n'
    )
    monkeypatch.setenv("SCENSHOP_CONFIG_FILE", str(cfg))
    monkeypatch.setenv("SCENSHOP_API__PORT", "7100")  # env beats file
    s = Settings()
    assert s.profile == Profile.CLOUD
    assert s.api.port == 7100
    assert s.retention.days == 3
    assert s.content.adult_allowed_cloud_providers == ["groq-whisper"]


def test_constructor_overrides_win(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_PROFILE", "local")
    assert Settings(profile=Profile.CLOUD).profile == Profile.CLOUD


def test_ensure_dirs(tmp_path: Path) -> None:
    s = Settings(data_dir=tmp_path / "x")
    s.ensure_dirs()
    for d in (s.jobs_dir, s.media_dir, s.models_dir, s.logs_dir):
        assert d.is_dir()


def test_invalid_port_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_API__PORT", "70000")
    with pytest.raises(ValueError, match="port"):
        Settings()
