import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from scenshop.domain.errors import ErrorCode
from scenshop.interfaces.cli.app import app

runner = CliRunner()


def test_doctor_json_is_valid_and_complete() -> None:
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert {"hardware", "providers", "defaults", "keys", "version"} <= set(data)
    assert set(data["defaults"]) == {"general", "adult"}


def test_doctor_json_never_prints_key_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-do-not-print-me-0123456789")
    result = runner.invoke(app, ["doctor", "--json"])
    assert "sk-do-not-print-me" not in result.output
    assert json.loads(result.stdout)["keys"]["openai_api_key"] is True


def test_doctor_pretty_and_bundle(tmp_path: Path) -> None:
    bundle = tmp_path / "diag.zip"
    result = runner.invoke(app, ["doctor", "--bundle", str(bundle)])
    assert result.exit_code == 0, result.output
    assert "Providers" in result.output
    assert bundle.is_file()


def test_inspect_missing_file_exits_2() -> None:
    result = runner.invoke(app, ["inspect", "/definitely/not/here.mp4"])
    assert result.exit_code == 2
    assert ErrorCode.MEDIA_NOT_FOUND.value in result.output


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_inspect_real_file(tmp_path: Path) -> None:
    wav = tmp_path / "t.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(wav)],
        check=True,
    )
    pretty = runner.invoke(app, ["inspect", str(wav)])
    assert pretty.exit_code == 0, pretty.output
    assert "primary audio" in pretty.output
    as_json = runner.invoke(app, ["inspect", str(wav), "--json"])
    data = json.loads(as_json.stdout)
    assert data["media"]["streams"][0]["kind"] == "audio"
    assert data["detection"] is None


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_inspect_detect_with_fake_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_PROVIDERS", "true")
    wav = tmp_path / "t.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", str(wav)],
        check=True,
    )
    pretty = runner.invoke(app, ["inspect", str(wav), "--detect"])
    assert pretty.exit_code == 0, pretty.output
    assert "language: ja" in pretty.output
    data = json.loads(runner.invoke(app, ["inspect", str(wav), "--detect", "--json"]).stdout)
    assert data["detection"]["language"] == "ja"
    assert data["detection"]["provider"] == "fake-stt"


def test_inspect_detect_reports_unavailable_provider_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scenshop.adapters.fakes.wav import write_silence

    monkeypatch.setattr("scenshop.services.providers_factory.module_exists", lambda _m: False)
    wav = write_silence(tmp_path / "t.wav", 1.0)
    result = runner.invoke(app, ["inspect", str(wav), "--detect"])
    assert result.exit_code == 3
    assert "provider_unavailable" in result.output


def test_dub_has_switches_to_skip_the_optional_stages() -> None:
    """Checked on the command definition: rendered --help is wrapped and coloured per terminal."""
    import typer.main

    command: Any = typer.main.get_command(app)
    dub = command.commands["dub"]
    flags = {flag for param in dub.params for flag in (*param.opts, *param.secondary_opts)}
    assert {"--no-separation", "--no-diarization"} <= flags


def test_cloning_needs_consent_on_the_command_line(tmp_path: Path) -> None:
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    result = runner.invoke(app, ["dub", str(wav), "--audio", "--clone-voice", "--yes"])
    assert result.exit_code != 0
    assert "consent" in result.output.lower()


def test_cloning_is_refused_for_adult_jobs_on_the_command_line(tmp_path: Path) -> None:
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF")
    result = runner.invoke(
        app, ["dub", str(wav), "--audio", "--adult", "--clone-voice", "--i-have-consent", "--yes"]
    )
    assert result.exit_code != 0
    assert "adult" in result.output.lower()
