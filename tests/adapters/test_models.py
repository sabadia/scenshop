"""Model manager: provider ModelManaged implementations, the service, and the CLI."""

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from scenshop.adapters.separate.audio_separator import MODEL, AudioSeparatorSeparator
from scenshop.adapters.stt.faster_whisper import FasterWhisperStt
from scenshop.adapters.tts import kokoro as kokoro_module
from scenshop.adapters.tts.kokoro import FILES, KokoroSynthesizer
from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError, ScenshopError
from scenshop.domain.hardware import FfmpegCapabilities, HardwareProfile
from scenshop.interfaces.cli.app import app
from scenshop.ports.models import ModelManaged
from scenshop.services.models import MANAGED_PROVIDERS, ModelManager

HW = HardwareProfile(
    system="X", machine="y", cpu_count=4, ffmpeg=FfmpegCapabilities(path="f", ffprobe_path="p")
)


def noop(*_: Any) -> None:
    return None


# ---- Kokoro -----------------------------------------------------------------------------------


def fake_ensure(directory: Path, **_: Any) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        (directory / name).write_bytes(b"x" * 10)
    return directory / "kokoro-v1.0.onnx", directory / "voices-v1.0.bin"


def test_kokoro_lists_pulls_and_removes_its_files(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(kokoro_module, "ensure_model_files", fake_ensure)
    synth = KokoroSynthesizer(settings=settings, hardware=HW)
    assert isinstance(synth, ModelManaged)
    before = synth.models()
    assert [m.installed for m in before] == [False, False]
    assert before[0].size_bytes == FILES["kokoro-v1.0.onnx"][0]  # expected download size
    after = synth.pull(noop)
    assert [m.installed for m in after] == [True, True]
    assert all(m.size_bytes == 10 for m in after)
    assert synth.remove() == 20
    assert [m.installed for m in synth.models()] == [False, False]


def test_kokoro_never_deletes_a_user_supplied_directory(settings: Settings, tmp_path: Path) -> None:
    mine = tmp_path / "mine"
    mine.mkdir()
    for name in FILES:
        (mine / name).write_bytes(b"keep")
    synth = KokoroSynthesizer(
        settings=settings.model_copy(update={"kokoro_model_dir": mine}), hardware=HW
    )
    assert all(not m.managed and m.installed for m in synth.models())
    with pytest.raises(ProviderError) as exc:
        synth.remove()
    assert exc.value.code is ErrorCode.INVALID_REQUEST
    assert all((mine / n).read_bytes() == b"keep" for n in FILES)


# ---- audio-separator --------------------------------------------------------------------------


def test_separator_models_cover_weights_and_config_only(settings: Settings) -> None:
    sep = AudioSeparatorSeparator(settings=settings, hardware=HW)
    assert [m.installed for m in sep.models()] == [False]
    assert sep.remove() == 0
    folder = settings.models_dir / "separation"
    folder.mkdir(parents=True)
    stem = Path(MODEL).stem
    (folder / MODEL).write_bytes(b"w" * 100)
    (folder / f"{stem}.yaml").write_bytes(b"c" * 5)
    (folder / "other_model.ckpt").write_bytes(b"o" * 7)
    info = sep.models()[0]
    assert (info.installed, info.size_bytes) == (True, 105)
    assert sep.remove() == 105
    assert (folder / "other_model.ckpt").exists()  # someone else's model is untouched
    assert not (folder / MODEL).exists()


def test_separator_pull_loads_the_model_in_a_scratch_directory(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    loaded: list[str] = []

    class FakeSeparator:
        def __init__(self, **kw: Any) -> None:
            self.kw = kw

        def load_model(self, model_filename: str) -> None:
            loaded.append(model_filename)
            (Path(self.kw["model_file_dir"]) / model_filename).write_bytes(b"w")

    module = types.SimpleNamespace(Separator=FakeSeparator)
    monkeypatch.setitem(sys.modules, "audio_separator", types.SimpleNamespace(separator=module))
    monkeypatch.setitem(sys.modules, "audio_separator.separator", module)
    result = AudioSeparatorSeparator(settings=settings, hardware=HW).pull(noop)
    assert loaded == [MODEL]
    assert result[0].installed


# ---- faster-whisper ---------------------------------------------------------------------------


@pytest.fixture
def fake_download(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    calls: list[tuple[str, bool]] = []

    def download_model(
        size: str, local_files_only: bool = False, cache_dir: str | None = None
    ) -> str:
        calls.append((size, local_files_only))
        if size == "bogus":
            raise ValueError("Invalid model size")
        snap = Path(cache_dir or "") / f"models--Systran--faster-whisper-{size}/snapshots/abc"
        if not snap.is_dir():
            if local_files_only:
                raise FileNotFoundError("not cached")
            snap.mkdir(parents=True)
            (snap / "model.bin").write_bytes(b"m" * 50)
        return str(snap)

    module = types.SimpleNamespace(download_model=download_model)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(utils=module))
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", module)
    return calls


def test_whisper_lists_pulls_and_removes_one_model(
    settings: Settings, fake_download: list[tuple[str, bool]]
) -> None:
    stt = FasterWhisperStt(settings=settings.model_copy(update={"stt_model": "small"}), hardware=HW)
    assert not stt.models()[0].installed
    done = stt.pull(noop)[0]
    assert (done.installed, done.size_bytes, done.name) == (True, 50, "small")
    assert ("small", True) in fake_download  # listing never downloads
    assert stt.remove() == 50
    assert not stt.models()[0].installed
    assert stt.remove() == 0  # nothing left to remove


def test_whisper_bad_model_name_is_a_clean_error(
    settings: Settings, fake_download: list[tuple[str, bool]]
) -> None:
    stt = FasterWhisperStt(settings=settings.model_copy(update={"stt_model": "bogus"}), hardware=HW)
    with pytest.raises(ProviderError) as exc:
        stt.pull(noop)
    assert "ValueError" in exc.value.message
    assert "Invalid model size" not in exc.value.message


# ---- service and CLI --------------------------------------------------------------------------


def test_service_rejects_unknown_providers_and_skips_missing_extras(settings: Settings) -> None:
    manager = ModelManager(settings, HW)
    with pytest.raises(ScenshopError) as exc:
        manager.remove("nope")
    assert exc.value.code is ErrorCode.INVALID_REQUEST
    listed = {m.provider for m in manager.installed_and_missing()}
    assert {"kokoro", "audio-separator"} <= listed  # no heavy import needed to list these
    assert set(MANAGED_PROVIDERS) >= listed


def test_cli_ls_json_pull_and_rm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(kokoro_module, "ensure_model_files", fake_ensure)
    runner = CliRunner()
    result = runner.invoke(app, ["models", "ls", "--json"])
    assert result.exit_code == 0, result.output
    rows = json.loads(result.stdout)
    kokoro = [r for r in rows if r["provider"] == "kokoro"]
    assert [r["installed"] for r in kokoro] == [False, False]

    pulled = runner.invoke(app, ["models", "pull", "kokoro"])
    assert pulled.exit_code == 0, pulled.output
    rows = json.loads(runner.invoke(app, ["models", "ls", "--json"]).stdout)
    assert [r["installed"] for r in rows if r["provider"] == "kokoro"] == [True, True]

    declined = runner.invoke(app, ["models", "rm", "kokoro"], input="n\n")
    assert declined.exit_code != 0  # aborted at the prompt
    still = json.loads(runner.invoke(app, ["models", "ls", "--json"]).stdout)
    assert [r["installed"] for r in still if r["provider"] == "kokoro"] == [True, True]
    removed = runner.invoke(app, ["models", "rm", "kokoro", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert "freed" in removed.output

    bad = runner.invoke(app, ["models", "pull", "nope"])
    assert bad.exit_code == 2  # invalid request
