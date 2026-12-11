"""The soak harness itself works (a few seconds; the long runs are for CI nightly and releases)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
SCRIPT = Path(__file__).parents[1] / "scripts" / "soak.py"


def test_a_short_soak_run_settles_cleanly() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--duration", "4", "--concurrency", "2", "--seed", "7"],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert lines[-1] == {"ok": True, "problems": []}
    final = lines[-2]
    assert final["label"] == "final"
    assert final["workers"] == 0
    assert final["jobs"] > 0
    assert final["cancelled"] > 0  # the mix really includes cancellations
