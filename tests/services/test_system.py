import json
import zipfile
from pathlib import Path

from pydantic import SecretStr

from scenshop.config.settings import Settings
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.domain.providers import CATALOG, ProviderKind
from scenshop.services.system import build_report, write_bundle

HW = HardwareProfile(
    system="Linux", machine="x86_64", cpu_count=4, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="/f", ffprobe_path="/p", has_loudnorm_filter=True),
)  # fmt: skip


def test_report_lists_every_provider_and_both_default_resolutions(settings: Settings) -> None:
    report = build_report(settings, HW, has_module=lambda m: True, has_rubberband_cli=False)
    assert {p.name for p in report.providers} == {p.name for p in CATALOG}
    assert set(report.defaults) == {"general", "adult"}
    assert report.defaults["adult"].name(ProviderKind.TTS) == "kokoro"
    assert report.platform == "Linux x86_64"
    assert not report.issues


def test_report_flags_missing_ffmpeg(settings: Settings) -> None:
    bare = HW.model_copy(update={"ffmpeg": FfmpegCapabilities()})
    report = build_report(settings, bare, has_module=lambda m: False, has_rubberband_cli=False)
    assert any("ffmpeg" in i for i in report.issues)
    assert not report.defaults["general"].ok


def test_report_never_contains_secret_values(tmp_path: Path) -> None:
    secret = "sk-very-secret-value-1234567890"
    settings = Settings(data_dir=tmp_path / "d", openai_api_key=SecretStr(secret))
    report = build_report(settings, HW, has_module=lambda m: True, has_rubberband_cli=False)
    assert secret not in report.model_dump_json()
    assert report.keys["openai_api_key"] is True
    assert report.keys["groq_api_key"] is False


def test_bundle_contains_report_settings_and_logs_only(tmp_path: Path) -> None:
    secret = "sk-very-secret-value-1234567890"
    settings = Settings(data_dir=tmp_path / "d", openai_api_key=SecretStr(secret))
    settings.logs_dir.mkdir(parents=True)
    (settings.logs_dir / "scenshop-cli.log").write_text('{"message": "hello"}\n')
    (settings.media_dir).mkdir(parents=True)
    (settings.media_dir / "private.mp4").write_bytes(b"not for bundles")
    report = build_report(settings, HW, has_module=lambda m: True, has_rubberband_cli=False)
    out = write_bundle(report, settings, tmp_path / "out" / "diag.zip")
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        assert names == {"report.json", "settings.json", "logs/scenshop-cli.log"}
        blob = b"".join(zf.read(n) for n in names)
        assert json.loads(zf.read("settings.json"))["openai_api_key"] == "***set***"
    assert secret.encode() not in blob
    assert b"not for bundles" not in blob
