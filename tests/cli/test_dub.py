"""CLI dub/jobs against fake providers with real spawned workers."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from scenshop.adapters.fakes.wav import write_silence
from scenshop.interfaces.cli.app import app

pytestmark = pytest.mark.integration
runner = CliRunner()


@pytest.fixture(autouse=True)
def fake_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_PROVIDERS", "true")


@pytest.fixture
def media(tmp_path: Path) -> Path:
    return write_silence(tmp_path / "in" / "clip.wav", 10.0)


def test_dub_subtitles_with_yes_delivers_files(media: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    result = runner.invoke(
        app, ["dub", str(media), "--subs", "--no-audio", "--yes", "--to", "en", "-o", str(out)]
    )
    assert result.exit_code == 0, result.output
    srt = out / "clip.en.srt"
    assert srt.read_text().startswith("1\n00:00:00,000 --> 00:00:02,500")
    assert not (out / "clip.report.json").exists()  # the report stays in the job directory


def test_dub_default_output_is_next_to_the_input(media: Path) -> None:
    result = runner.invoke(app, ["dub", str(media), "--audio", "--yes"])
    assert result.exit_code == 0, result.output
    assert (media.parent / "clip.en.dub.m4a").is_file()


def test_interactive_confirmation_accepts_detection(media: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["dub", str(media), "--subs", "-o", str(tmp_path / "o")], input="\n"
    )
    assert result.exit_code == 0, result.output
    assert "Detected language: ja" in result.output


def test_interactive_confirmation_can_abort(media: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app, ["dub", str(media), "--subs", "-o", str(tmp_path / "o")], input="n\n"
    )
    assert result.exit_code == 130
    assert not (tmp_path / "o" / "clip.en.srt").exists()


def test_no_outputs_requested_without_a_terminal_is_an_error(media: Path) -> None:
    result = runner.invoke(app, ["dub", str(media), "--yes"])
    assert result.exit_code == 2
    assert "--audio and/or --subs" in result.output


def test_missing_file_exits_2(tmp_path: Path) -> None:
    result = runner.invoke(app, ["dub", str(tmp_path / "nope.wav"), "--subs", "--yes"])
    assert result.exit_code == 2
    assert "media_not_found" in result.output


def test_same_source_and_target_is_rejected(media: Path) -> None:
    result = runner.invoke(app, ["dub", str(media), "--subs", "--from", "en", "--to", "en"])
    assert result.exit_code != 0


def test_provider_failure_exits_nonzero_and_can_be_resumed(
    media: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCENSHOP_FAKE_FAIL", "translate")
    failed = runner.invoke(app, ["dub", str(media), "--subs", "--yes"])
    assert failed.exit_code == 1
    assert "provider_failed" in failed.output

    listing = json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)
    assert [j["state"] for j in listing] == ["failed"]
    prefix = listing[0]["id"][:8]

    shown = runner.invoke(app, ["jobs", "show", prefix])
    assert "provider_failed" in shown.output

    monkeypatch.delenv("SCENSHOP_FAKE_FAIL")
    resumed = runner.invoke(app, ["jobs", "resume", prefix, "-o", str(tmp_path / "res")])
    assert resumed.exit_code == 0, resumed.output
    assert (tmp_path / "res" / "clip.en.srt").is_file()
    detail = json.loads(runner.invoke(app, ["jobs", "show", prefix, "--json"]).stdout)
    assert detail["state"] == "succeeded"


def test_jobs_unknown_id_and_empty_listing() -> None:
    assert runner.invoke(app, ["jobs", "ls"]).exit_code == 0
    missing = runner.invoke(app, ["jobs", "show", "deadbeef"])
    assert missing.exit_code == 2
    assert "job_not_found" in missing.output


def test_cancel_of_a_finished_job_is_harmless(media: Path) -> None:
    runner.invoke(app, ["dub", str(media), "--subs", "--yes"])
    job_id = json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)[0]["id"]
    result = runner.invoke(app, ["jobs", "cancel", job_id])
    assert result.exit_code == 0
    assert "succeeded" in result.output


def test_source_subs_flag_delivers_both_languages(media: Path, tmp_path: Path) -> None:
    out = tmp_path / "o"
    result = runner.invoke(
        app, ["dub", str(media), "--subs", "--source-subs", "--yes", "-o", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert (out / "clip.en.srt").is_file()
    assert (out / "clip.ja.srt").is_file()


def test_transcript_edit_and_rerender_from_the_command_line(media: Path, tmp_path: Path) -> None:
    first = runner.invoke(app, ["dub", str(media), "--subs", "--yes", "-o", str(tmp_path / "a")])
    assert first.exit_code == 0, first.output
    prefix = json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)[0]["id"][:8]

    shown = json.loads(runner.invoke(app, ["jobs", "transcript", prefix, "--json"]).stdout)
    assert shown["lines"][0]["text"] == "[en] line 0"
    assert runner.invoke(app, ["jobs", "transcript", prefix]).exit_code == 0

    saved = runner.invoke(app, ["jobs", "edit", prefix, "0=[bold]Fixed[/bold] line"])
    assert saved.exit_code == 0, saved.output
    again = runner.invoke(app, ["jobs", "rerender", prefix, "-o", str(tmp_path / "b")])
    assert again.exit_code == 0, again.output
    assert "[bold]Fixed[/bold] line" in (tmp_path / "b" / "clip.en.srt").read_text()
    edited = json.loads(runner.invoke(app, ["jobs", "transcript", prefix, "--json"]).stdout)
    assert edited["lines"][0]["edited"] is True


@pytest.mark.parametrize("entry", ["no-equals", "x=text", "=text", "3="])
def test_edit_rejects_malformed_entries(entry: str) -> None:
    result = runner.invoke(app, ["jobs", "edit", "deadbeef", entry])
    assert result.exit_code == 2


def test_jobs_purge_all_with_preview_and_confirmation(media: Path, tmp_path: Path) -> None:
    done = runner.invoke(app, ["dub", str(media), "--subs", "--yes", "-o", str(tmp_path / "a")])
    assert done.exit_code == 0, done.output
    assert len(json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)) == 1

    preview = runner.invoke(app, ["jobs", "purge", "--all", "--dry-run"])
    assert preview.exit_code == 0
    assert "would remove 1 job(s)" in preview.output
    assert len(json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)) == 1

    declined = runner.invoke(app, ["jobs", "purge", "--all"], input="n\n")
    assert declined.exit_code == 1
    assert len(json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)) == 1

    removed = runner.invoke(app, ["jobs", "purge", "--all", "--yes"])
    assert removed.exit_code == 0, removed.output
    assert "removed 1 job(s)" in removed.output
    assert json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout) == []
    assert (
        runner.invoke(app, ["jobs", "purge", "--all", "--yes"]).output.strip()
        == "nothing to remove"
    )
    assert (tmp_path / "a" / "clip.en.srt").is_file()  # delivered files are the user's, not ours


def test_jobs_purge_by_age_keeps_recent_jobs(media: Path, tmp_path: Path) -> None:
    runner.invoke(app, ["dub", str(media), "--subs", "--yes", "-o", str(tmp_path / "a")])
    result = runner.invoke(app, ["jobs", "purge", "--older-than", "7d", "--yes"])
    assert result.output.strip() == "nothing to remove"
    assert len(json.loads(runner.invoke(app, ["jobs", "ls", "--json"]).stdout)) == 1


@pytest.mark.parametrize("args", [["--all", "--older-than", "1d"], ["--older-than", "soon"]])
def test_jobs_purge_rejects_bad_options(args: list[str]) -> None:
    assert runner.invoke(app, ["jobs", "purge", *args]).exit_code != 0
