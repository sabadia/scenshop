"""Shared test helpers."""

import json
import os
from pathlib import Path

SNAPSHOT_DIR = Path(__file__).parent / "snapshots"


def assert_json_snapshot(name: str, data: object) -> None:
    """Compare ``data`` to ``tests/snapshots/<name>``; set UPDATE_SNAPSHOTS=1 to rewrite."""
    path = SNAPSHOT_DIR / name
    rendered = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not path.exists():
        path.write_text(rendered)
        return
    assert path.read_text() == rendered, f"snapshot {name} changed; rerun with UPDATE_SNAPSHOTS=1"
