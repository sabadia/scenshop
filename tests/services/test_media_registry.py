"""Media registry: safe names, size cap, id hygiene."""

from pathlib import Path

import pytest

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.services.media_registry import MediaRegistry, safe_filename


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("clip.mp4", "clip.mp4"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\a b.mkv", "a_b.mkv"),
        (".hidden", "hidden"),
        ("", "upload"),
        (None, "upload"),
        ("ünï.wav", "_n_.wav"),
        ("x" * 500 + ".wav", "x" * 120),
    ],
)
def test_safe_filename(raw: str | None, expected: str) -> None:
    assert safe_filename(raw) == expected


def test_upload_round_trip_and_cleanup(settings: Settings) -> None:
    registry = MediaRegistry(settings)
    session = registry.begin_upload("a.wav")
    session.write(b"abc")
    session.write(b"def")
    record = session.commit()
    assert record.size_bytes == 6
    assert registry.get(record.id).path.read_bytes() == b"abcdef"
    registry.delete(record.id)
    with pytest.raises(ScenshopError) as exc:
        registry.get(record.id)
    assert exc.value.code is ErrorCode.MEDIA_NOT_FOUND


def test_limit_aborts_and_removes_partial_file(settings: Settings) -> None:
    settings.api = settings.api.model_copy(update={"max_upload_mb": 1})
    registry = MediaRegistry(settings)
    session = registry.begin_upload("big.bin")
    with pytest.raises(ScenshopError) as exc:
        session.write(b"\0" * (1024 * 1024 + 1))
    assert exc.value.code is ErrorCode.UPLOAD_TOO_LARGE
    assert list(registry.root.iterdir()) == []


def test_register_requires_opt_in_and_existing_file(settings: Settings, tmp_path: Path) -> None:
    file = tmp_path / "x.wav"
    file.write_bytes(b"1")
    with pytest.raises(ScenshopError) as exc:
        MediaRegistry(settings).register_path(str(file))
    assert exc.value.code is ErrorCode.FORBIDDEN
    settings.api = settings.api.model_copy(update={"allow_local_paths": True})
    registry = MediaRegistry(settings)
    record = registry.register_path(str(file))
    assert record.path == file.resolve()
    with pytest.raises(ScenshopError):
        registry.register_path(str(tmp_path / "missing.wav"))


def test_get_rejects_forged_ids_and_deleted_sources(settings: Settings, tmp_path: Path) -> None:
    settings.api = settings.api.model_copy(update={"allow_local_paths": True})
    registry = MediaRegistry(settings)
    for bad in ("../x", "A" * 32, "short", "0" * 32):
        with pytest.raises(ScenshopError):
            registry.get(bad)
    file = tmp_path / "gone.wav"
    file.write_bytes(b"1")
    record = registry.register_path(str(file))
    file.unlink()
    with pytest.raises(ScenshopError):
        registry.get(record.id)
