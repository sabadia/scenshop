"""Generate the committed OpenAPI document: ``python -m scenshop.interfaces.api.openapi``."""

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from scenshop.config.settings import Settings
from scenshop.interfaces.api.app import create_app


def generate() -> dict[str, Any]:
    """The schema is independent of settings; build it against a throwaway data dir."""
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Settings(data_dir=Path(tmp)))
        return app.openapi()


def render(spec: dict[str, Any]) -> str:
    return json.dumps(spec, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":  # pragma: no cover
    sys.stdout.write(render(generate()))
