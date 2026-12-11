"""audio-separator adapter with a fake engine (the real model is covered by an opt-in test)."""

import sys
import types
from pathlib import Path
from typing import Any, ClassVar

import pytest

from scenshop.adapters.separate.audio_separator import (
    BACKGROUND,
    MODEL,
    VOCALS,
    AudioSeparatorSeparator,
    resolve_stem,
)
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import FfmpegCapabilities, HardwareProfile

HW = HardwareProfile(
    system="X", machine="y", cpu_count=4, ffmpeg=FfmpegCapabilities(path="f", ffprobe_path="p")
)
SECRET = "private-recording-name"


class FakeSeparatorLib:
    """Stands in for ``audio_separator.separator.Separator``."""

    instances: ClassVar[list["FakeSeparatorLib"]] = []
    produce: ClassVar[tuple[str, ...]] = (VOCALS, BACKGROUND)
    relative = True
    fail = False

    def __init__(self, **kw: Any) -> None:
        self.kw = kw
        self.loaded: str | None = None
        self.names: dict[str, str] | None = None
        FakeSeparatorLib.instances.append(self)

    def load_model(self, model_filename: str) -> None:
        self.loaded = model_filename

    def separate(self, path: str, names: dict[str, str]) -> list[str]:
        if self.fail:
            raise RuntimeError(f"cannot read {SECRET}")
        self.names = names
        out = Path(self.kw["output_dir"])
        files = []
        for stem in self.produce:
            (out / f"{stem}.wav").write_bytes(b"RIFF")
            files.append(f"{stem}.wav" if self.relative else str(out / f"{stem}.wav"))
        return files


@pytest.fixture(autouse=True)
def fake_lib(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSeparatorLib.instances = []
    FakeSeparatorLib.produce = (VOCALS, BACKGROUND)
    FakeSeparatorLib.relative = True
    FakeSeparatorLib.fail = False
    module = types.SimpleNamespace(Separator=FakeSeparatorLib)
    monkeypatch.setitem(sys.modules, "audio_separator", types.SimpleNamespace(separator=module))
    monkeypatch.setitem(sys.modules, "audio_separator.separator", module)


def progress_log() -> tuple[list[tuple[float, str | None]], Any]:
    log: list[tuple[float, str | None]] = []
    return log, lambda f, m=None: log.append((f, m))


@pytest.mark.parametrize("relative", [True, False])
def test_returns_both_stems_whether_the_library_reports_relative_or_absolute_paths(
    settings: Settings, tmp_path: Path, relative: bool
) -> None:
    FakeSeparatorLib.relative = relative
    log, progress = progress_log()
    result = AudioSeparatorSeparator(settings=settings, hardware=HW).separate(
        tmp_path / "in.wav", tmp_path / "stems", progress
    )
    assert result.vocals == tmp_path / "stems" / "vocals.wav"
    assert result.background == tmp_path / "stems" / "background.wav"
    engine = FakeSeparatorLib.instances[0]
    assert engine.loaded == MODEL
    assert engine.names == {"Vocals": "vocals", "Instrumental": "background"}
    assert engine.kw["model_file_dir"] == str(settings.models_dir / "separation")
    assert [f for f, _ in log][-1] == 1.0


def test_model_can_be_overridden_by_setting(settings: Settings, tmp_path: Path) -> None:
    custom = settings.model_copy(update={"separation_model": "other.ckpt"})
    AudioSeparatorSeparator(settings=custom, hardware=HW).separate(
        tmp_path / "in.wav", tmp_path / "s", lambda *_: None
    )
    assert FakeSeparatorLib.instances[0].loaded == "other.ckpt"


def test_a_missing_stem_is_a_clear_error(settings: Settings, tmp_path: Path) -> None:
    FakeSeparatorLib.produce = (VOCALS,)
    with pytest.raises(ProviderError, match="both a vocals and a background") as exc:
        AudioSeparatorSeparator(settings=settings, hardware=HW).separate(
            tmp_path / "in.wav", tmp_path / "s", lambda *_: None
        )
    assert exc.value.code is ErrorCode.PROVIDER_FAILED


def test_library_errors_are_wrapped_without_their_message(
    settings: Settings, tmp_path: Path
) -> None:
    FakeSeparatorLib.fail = True
    with pytest.raises(ProviderError) as exc:
        AudioSeparatorSeparator(settings=settings, hardware=HW).separate(
            tmp_path / "in.wav", tmp_path / "s", lambda *_: None
        )
    assert SECRET not in exc.value.message
    assert "RuntimeError" in exc.value.message


def test_without_the_extra_installed_there_is_an_install_hint(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path
) -> None:
    monkeypatch.setitem(sys.modules, "audio_separator.separator", None)
    with pytest.raises(ProviderError, match="uv sync --extra separation"):
        AudioSeparatorSeparator(settings=settings, hardware=HW).separate(
            tmp_path / "in.wav", tmp_path / "s", lambda *_: None
        )


def test_resolve_stem_ignores_other_files_and_missing_paths(tmp_path: Path) -> None:
    (tmp_path / "vocals.wav").write_bytes(b"x")
    assert (
        resolve_stem(["x_(Vocals).wav", "vocals.wav"], "vocals", tmp_path)
        == tmp_path / "vocals.wav"
    )
    assert resolve_stem(["vocals.wav"], "background", tmp_path) is None
    assert resolve_stem(["gone/vocals.wav"], "vocals", tmp_path / "empty") is None


def test_registered_as_an_entry_point() -> None:
    from scenshop.services.registry import load_provider

    assert callable(load_provider("audio-separator"))


def test_optional_import_distinguishes_a_missing_package_from_a_missing_dependency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib

    from scenshop.adapters._optional import import_optional

    def fail(name: str) -> None:
        if name == "pkg.sub":
            raise ModuleNotFoundError("No module named 'audioread'", name="audioread")
        raise ModuleNotFoundError(f"No module named '{name}'", name=name)

    monkeypatch.setattr(importlib, "import_module", fail)
    with pytest.raises(ProviderError, match=r"needs 'audioread'"):
        import_optional("pkg.sub", "uv sync --extra x")
    with pytest.raises(ProviderError, match="'pkg' is not installed"):
        import_optional("pkg", "uv sync --extra x")

    def parent_missing(_name: str) -> None:
        raise ModuleNotFoundError("x", name="pkg")  # the parent package itself is absent

    monkeypatch.setattr(importlib, "import_module", parent_missing)
    with pytest.raises(ProviderError, match=r"'pkg\.sub' is not installed"):
        import_optional("pkg.sub", "uv sync --extra x")
