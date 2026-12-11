"""Per-stage checkpoints so a job resumes (or re-renders) without redoing earlier stages."""

import hashlib
import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from scenshop.domain.stage_outputs import StageOutput
from scenshop.domain.stages import Stage

T = TypeVar("T", bound=StageOutput)


def chain_key(previous: str, stage: Stage, extra: str) -> str:
    """Key of a stage: depends on everything upstream plus its own parameters."""
    return hashlib.sha256(f"{previous}|{stage.value}|{extra}".encode()).hexdigest()[:24]


def file_fingerprint(path: Path) -> str:
    st = path.stat()
    return hashlib.sha256(f"{path.name}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:24]


class _Checkpoint(BaseModel):
    key: str
    output: dict[str, object]


class Workspace:
    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        workdir.mkdir(parents=True, exist_ok=True)

    def _path(self, stage: Stage) -> Path:
        return self.workdir / f"{stage.value}.checkpoint.json"

    def save(self, stage: Stage, key: str, output: StageOutput) -> None:
        payload = _Checkpoint(key=key, output=json.loads(output.model_dump_json()))
        tmp = self._path(stage).with_suffix(".tmp")
        tmp.write_text(payload.model_dump_json(), encoding="utf-8")
        tmp.replace(self._path(stage))  # atomic: a crash never leaves a torn checkpoint

    def load(self, stage: Stage, key: str, output_type: type[T]) -> T | None:
        """The stored output if it matches ``key`` and its files still exist, else ``None``."""
        path = self._path(stage)
        if not path.is_file():
            return None
        try:
            payload = _Checkpoint.model_validate_json(path.read_text(encoding="utf-8"))
            if payload.key != key:
                return None
            output = output_type.model_validate(payload.output)
        except (ValidationError, ValueError, OSError):
            return None
        if any(not f.exists() for f in output.files):
            return None
        return output

    def peek(self, stage: Stage, output_type: type[T]) -> T | None:
        """The stored output whatever its key (for reading a finished job), else ``None``."""
        try:
            payload = _Checkpoint.model_validate_json(self._path(stage).read_text(encoding="utf-8"))
            return output_type.model_validate(payload.output)
        except (ValidationError, ValueError, OSError):
            return None

    def replace(self, stage: Stage, output: StageOutput) -> bool:
        """Overwrite a stored output, keeping its key. ``False`` if nothing is stored."""
        try:
            key = _Checkpoint.model_validate_json(self._path(stage).read_text(encoding="utf-8")).key
        except (ValidationError, ValueError, OSError):
            return False
        self.save(stage, key, output)
        return True

    def invalidate(self, stage: Stage) -> None:
        self._path(stage).unlink(missing_ok=True)
