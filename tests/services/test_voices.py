"""The voice catalogue lists what is usable now and never downloads or pays for anything."""

import pytest
from pydantic import SecretStr

from scenshop.config.settings import Settings
from scenshop.domain.hardware import HardwareProfile
from scenshop.services.voices import list_voices


@pytest.fixture
def hardware() -> HardwareProfile:
    return HardwareProfile.model_construct()  # not read: no provider here probes hardware


def _settings(tmp_path, **extra) -> Settings:  # type: ignore[no-untyped-def]
    return Settings(data_dir=tmp_path, **extra)


def test_the_fake_catalogue_is_filtered_by_language(tmp_path, hardware) -> None:  # type: ignore[no-untyped-def]
    settings = _settings(tmp_path, fake_providers=True)
    assert {v.language for v in list_voices(settings, hardware, "fr")} == {"fr"}
    assert [v.provider for v in list_voices(settings, hardware, "fr")] == ["fake", "fake"]


def test_a_keyed_cloud_provider_lists_its_premade_voices_without_a_network_call(
    tmp_path, hardware, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    for var in ("ELEVENLABS_API_KEY", "SCENSHOP_ELEVENLABS_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    settings = _settings(tmp_path, elevenlabs_api_key=SecretStr("k"))
    voices = list_voices(settings, hardware, "en")
    assert voices
    assert {v.provider for v in voices} == {"elevenlabs-tts"}
    assert all(v.language == "en" for v in voices)


def test_a_local_model_that_is_not_on_disk_is_left_out_instead_of_downloaded(
    tmp_path, hardware, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    for var in ("ELEVENLABS_API_KEY", "SCENSHOP_ELEVENLABS_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    settings = _settings(tmp_path)  # empty data dir: no Kokoro files
    assert all(v.provider != "kokoro" for v in list_voices(settings, hardware, "en"))
