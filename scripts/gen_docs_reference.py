"""Build-time reference pages, generated from the code so they cannot drift.

- ``reference/cli.md``: the ``--help`` of every command, exactly as the installed CLI prints it.
- ``reference/api.md``: every REST operation from the OpenAPI document, plus a downloadable
  ``openapi.json``.
"""

import json
import os
import tempfile
from pathlib import Path

import mkdocs_gen_files
import typer.main
from typer.testing import CliRunner

from scenshop.interfaces.cli.app import app

ROOT = Path(__file__).resolve().parents[1]
RUNNER = CliRunner(env={"NO_COLOR": "1", "COLUMNS": "100", "TERM": "dumb"})


def command_paths() -> list[list[str]]:
    """Every command path, e.g. ``[], ["dub"], ["jobs", "ls"]``."""
    found: list[list[str]] = [[]]

    def walk(group: object, prefix: list[str]) -> None:
        commands = getattr(group, "commands", None)
        if not commands:
            return
        for name, command in sorted(commands.items()):
            path = [*prefix, name]
            found.append(path)
            walk(command, path)

    walk(typer.main.get_command(app), [])
    return found


def cli_page() -> str:
    out = ["# CLI reference", "", "Generated from the installed commands.", ""]
    for path in command_paths():
        title = " ".join(["scenshop", *path])
        result = RUNNER.invoke(app, [*path, "--help"], terminal_width=100)
        out += [f"## `{title}`", "", "```text", result.output.rstrip(), "```", ""]
    return "\n".join(out)


def api_page() -> str:
    spec = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    out = [
        "# REST API reference",
        "",
        f"OpenAPI {spec['openapi']}, API version {spec['info']['version']}. "
        "[Download openapi.json](../openapi.json) to generate a client.",
        "",
        "Errors use `application/problem+json` with a stable `code`; see the "
        "[stability policy](../stability.md).",
        "",
    ]
    by_tag: dict[str, list[tuple[str, str, dict[str, object]]]] = {}
    for path, methods in spec["paths"].items():
        for method, op in methods.items():
            by_tag.setdefault((op.get("tags") or ["other"])[0], []).append((method, path, op))
    for tag, ops in sorted(by_tag.items()):
        out += [f"## {tag}", "", "| Method | Path | What it does |", "|---|---|---|"]
        for method, path, op in sorted(ops, key=lambda o: (o[1], o[0])):
            summary = str(op.get("summary", "")).replace("|", "\\|")
            out.append(f"| `{method.upper()}` | `{path}` | {summary} |")
        out.append("")
    out += ["## Schemas", ""]
    out += [f"- `{name}`" for name in sorted(spec.get("components", {}).get("schemas", {}))]
    return "\n".join(out) + "\n"


os.environ.setdefault(
    "SCENSHOP_DATA_DIR", tempfile.mkdtemp(prefix="scenshop-docs-")
)  # not real data
with mkdocs_gen_files.open("reference/cli.md", "w") as handle:
    handle.write(cli_page())
with mkdocs_gen_files.open("reference/api.md", "w") as handle:
    handle.write(api_page())
with mkdocs_gen_files.open("openapi.json", "w") as handle:
    handle.write((ROOT / "openapi.json").read_text(encoding="utf-8"))
