from typer.testing import CliRunner

from scenshop import __version__
from scenshop.interfaces.cli.app import app


def test_version_flag() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"scenshop {__version__}"


def test_no_args_shows_help() -> None:
    result = CliRunner().invoke(app, [])
    assert "AI video and audio dubbing engine" in result.output
