"""Uploaded and registered media, addressed by opaque ids (the API never exposes paths)."""

import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ScenshopError

_ID = re.compile(r"^[0-9a-f]{32}$")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_META = "meta.json"
MAX_NAME = 120


def safe_filename(name: str | None) -> str:
    """A bare, conservative file name: no directories, no control or exotic characters."""
    base = Path((name or "").replace("\\", "/")).name
    cleaned = _UNSAFE.sub("_", base).lstrip(".")[:MAX_NAME]
    return cleaned or "upload"


class MediaRecord(BaseModel):
    id: str
    filename: str
    size_bytes: int
    created_at: datetime
    source: Literal["upload", "local"]
    path: Path  # server-side only; never serialised into API responses


class UploadSession:
    """A streamed upload: write chunks, then ``commit`` (or ``abort``)."""

    def __init__(self, registry: "MediaRegistry", filename: str, limit_bytes: int) -> None:
        self._registry = registry
        self._limit = limit_bytes
        self.id = uuid4().hex
        self.filename = safe_filename(filename)
        self._dir = registry.root / self.id
        self._dir.mkdir(parents=True)
        self._path = self._dir / self.filename
        self._fh = self._path.open("wb")
        self._written = 0

    def write(self, chunk: bytes) -> None:
        self._written += len(chunk)
        if self._written > self._limit:
            self.abort()
            msg = f"upload exceeds the {self._limit // (1024 * 1024)} MiB limit"
            raise ScenshopError(msg, code=ErrorCode.UPLOAD_TOO_LARGE)
        self._fh.write(chunk)

    def commit(self) -> MediaRecord:
        self._fh.close()
        if self._written == 0:
            self.abort()
            msg = "the uploaded file is empty"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        record = MediaRecord(
            id=self.id,
            filename=self.filename,
            size_bytes=self._written,
            created_at=datetime.now(UTC),
            source="upload",
            path=self._path,
        )
        self._registry.write_meta(record)
        return record

    def abort(self) -> None:
        self._fh.close()
        shutil.rmtree(self._dir, ignore_errors=True)


class MediaRegistry:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.media_dir
        self.root.mkdir(parents=True, exist_ok=True)

    def begin_upload(self, filename: str | None) -> UploadSession:
        limit = self.settings.api.max_upload_mb * 1024 * 1024
        return UploadSession(self, filename or "upload", limit)

    def register_path(self, path: str) -> MediaRecord:
        """Reference a file already on the server's disk (only when ``allow_local_paths``)."""
        if not self.settings.api.allow_local_paths:
            msg = "registering local paths is disabled (set SCENSHOP_API__ALLOW_LOCAL_PATHS=true)"
            raise ScenshopError(msg, code=ErrorCode.FORBIDDEN)
        file = Path(path).expanduser().resolve()
        roots = [r.expanduser().resolve() for r in self.settings.api.local_path_roots]
        if roots and not any(file.is_relative_to(root) for root in roots):
            msg = "that location is not allowed (see api.local_path_roots)"
            raise ScenshopError(msg, code=ErrorCode.FORBIDDEN)
        if not file.is_file():
            msg = "no such file on the server"
            raise ScenshopError(msg, code=ErrorCode.MEDIA_NOT_FOUND)
        media_id = uuid4().hex
        (self.root / media_id).mkdir(parents=True)
        record = MediaRecord(
            id=media_id,
            filename=safe_filename(file.name),
            size_bytes=file.stat().st_size,
            created_at=datetime.now(UTC),
            source="local",
            path=file,
        )
        self.write_meta(record)
        return record

    def get(self, media_id: str) -> MediaRecord:
        if not _ID.match(media_id):  # also rules out path traversal
            raise self._missing()
        meta = self.root / media_id / _META
        try:
            record = MediaRecord.model_validate_json(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise self._missing() from None
        if not record.path.is_file():
            raise self._missing()
        return record

    def records(self) -> list[MediaRecord]:
        """Every entry that is still valid, oldest first."""
        found: list[MediaRecord] = []
        for entry in self.root.iterdir():
            if not _ID.match(entry.name):
                continue
            try:
                found.append(self.get(entry.name))
            except ScenshopError:
                continue
        return sorted(found, key=lambda r: r.created_at)

    def delete(self, media_id: str) -> None:
        """Remove an entry; uploaded bytes go with it, a registered original is never touched."""
        self.get(media_id)
        shutil.rmtree(self.root / media_id, ignore_errors=True)

    def write_meta(self, record: MediaRecord) -> None:
        (self.root / record.id / _META).write_text(
            json.dumps(json.loads(record.model_dump_json())), encoding="utf-8"
        )

    @staticmethod
    def _missing() -> ScenshopError:
        return ScenshopError("media not found", code=ErrorCode.MEDIA_NOT_FOUND)
