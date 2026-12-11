"""Check a built bundle: version, doctor, and a full dub with the fake providers.

python packaging/smoke.py dist-bundle/scenshop/scenshop[.exe]
"""

import json
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path


def run(exe: str, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(  # noqa: S603 - fixed argv
        [exe, *args], capture_output=True, text=True, timeout=240, env=env, check=False
    )
    if proc.returncode != 0:
        sys.exit(f"{' '.join(args)} failed ({proc.returncode}):\n{proc.stdout}\n{proc.stderr}")
    return proc


def main(exe: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        env = {
            **os.environ,
            "SCENSHOP_DATA_DIR": str(root / "data"),
            "SCENSHOP_FAKE_PROVIDERS": "true",
        }
        print(run(exe, "--version", env=env).stdout.strip())
        doctor = json.loads(run(exe, "doctor", "--json", env=env).stdout)
        assert doctor["providers"], "doctor listed no providers"
        clip = root / "clip.wav"
        with wave.open(str(clip), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 16000 * 8)
        run(exe, "dub", str(clip), "--subs", "--audio", "--yes", "-o", str(root / "out"), env=env)
        produced = sorted(p.name for p in (root / "out").iterdir())
        assert "clip.en.srt" in produced, produced
        assert any(n.startswith("clip.en.dub") for n in produced), produced
        print("bundle ok:", ", ".join(produced))


if __name__ == "__main__":
    main(sys.argv[1])
