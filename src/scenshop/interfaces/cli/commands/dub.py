"""``scenshop dub``."""

import contextlib
import shutil
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from scenshop.domain.errors import ErrorCode, ScenshopError
from scenshop.domain.jobs import (
    ArtifactKind,
    ContentRating,
    CostEstimate,
    DubRequest,
    Job,
    OutputSelection,
    Profile,
    ProviderOverrides,
    SubtitleFormat,
)
from scenshop.domain.language import LanguageDetection, normalize_language
from scenshop.hardware.selection import SKIP
from scenshop.interfaces.cli.errors import guarded
from scenshop.interfaces.cli.progress import Ask, follow, raise_for_job
from scenshop.interfaces.cli.state import get_state
from scenshop.services.media_registry import MediaRegistry
from scenshop.services.retention import sweep_expired


def _cost_summary(cost: CostEstimate) -> str:
    if not cost.lines:
        return "Estimated cost: [bold]$0.00[/bold] (local providers)"
    parts = ", ".join(f"{line.provider} ${line.usd:.4f}" for line in cost.lines)
    return f"Estimated cost: [bold]~${cost.total_usd:.4f}[/bold] ({parts})"


def _ask_language(console: Console) -> Ask:
    def ask(detection: LanguageDetection, cost: CostEstimate) -> str | None:
        console.print(
            f"Detected language: [bold]{detection.language}[/bold] "
            f"({detection.confidence:.0%} confidence)"
        )
        for alt in detection.alternatives[:3]:
            console.print(f"  also possible: {alt.language} ({alt.probability:.0%})")
        console.print(_cost_summary(cost))
        answer = typer.prompt(
            "Source language [Enter = accept, a code to override, n = abort]", default=""
        ).strip()
        if answer.lower() in {"n", "no", "abort"}:
            return None
        return normalize_language(answer) if answer else ""

    return ask


def _choose_outputs(audio: bool | None, subs: bool | None) -> OutputSelection:
    if audio is None and subs is None:
        if not sys.stdin.isatty():
            msg = "choose what to produce: --audio and/or --subs"
            raise ScenshopError(msg, code=ErrorCode.INVALID_REQUEST)
        audio = typer.confirm("Produce a dubbed audio track?", default=True)
        subs = typer.confirm("Produce translated subtitles?", default=True)
    return OutputSelection(dub_audio=bool(audio), subtitles=bool(subs))


def deliver(job: Job, out_dir: Path, console: Console) -> list[Path]:
    """Copy the job's deliverables next to the input (or ``--output``)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    deliverables = [a for a in job.artifacts if a.kind is not ArtifactKind.REPORT]
    table = Table("file", "kind", "size", box=None, header_style="bold")
    copied: list[Path] = []
    for artifact in deliverables:
        target = out_dir / artifact.filename
        shutil.copy2(artifact.path, target)
        copied.append(target)
        table.add_row(str(target), artifact.kind.value, f"{artifact.size_bytes / 1024:.0f} KiB")
    console.print(table)
    return copied


@guarded
def dub(
    ctx: typer.Context,
    file: Annotated[Path, typer.Argument(help="Video or audio file to process.")],
    audio: Annotated[
        bool | None, typer.Option("--audio/--no-audio", help="Produce a dubbed audio track.")
    ] = None,
    subs: Annotated[
        bool | None, typer.Option("--subs/--no-subs", help="Produce translated subtitles.")
    ] = None,
    to: Annotated[str, typer.Option("--to", help="Target language code.")] = "en",
    from_: Annotated[str, typer.Option("--from", help="Source language code, or 'auto'.")] = "auto",
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Accept the detected language without asking.")
    ] = False,
    keep_original: Annotated[
        bool,
        typer.Option(
            "--keep-original/--replace-original",
            help="Keep the original audio track beside the dub.",
        ),
    ] = True,
    subs_format: Annotated[
        str, typer.Option("--subs-format", help="Comma separated: srt,vtt.")
    ] = "srt",
    embed: Annotated[
        bool,
        typer.Option(
            "--embed/--no-embed", help="Add subtitles to the output video as a soft track."
        ),
    ] = True,
    glossary: Annotated[
        list[str],
        typer.Option("--glossary", help="Required rendering, as 'term=translation' (repeatable)."),
    ] = [],  # noqa: B006 - typer needs a list default
    source_subs: Annotated[
        bool, typer.Option("--source-subs", help="Also write subtitles in the source language.")
    ] = False,
    adult: Annotated[
        bool,
        typer.Option(
            "--adult",
            help="Mark the content as adult: only providers cleared for explicit content are used.",
        ),
    ] = False,
    profile: Annotated[Profile | None, typer.Option(help="local, hybrid or cloud.")] = None,
    stt: Annotated[str | None, typer.Option(help="Speech-to-text provider.")] = None,
    translator: Annotated[str | None, typer.Option(help="Translation provider.")] = None,
    tts: Annotated[str | None, typer.Option(help="Speech synthesis provider.")] = None,
    voice: Annotated[str | None, typer.Option(help="Use this voice for every speaker.")] = None,
    clone_voice: Annotated[
        bool,
        typer.Option(
            "--clone-voice",
            help="Use each speaker's own voice (needs --i-have-consent; never for adult jobs).",
        ),
    ] = False,
    consent: Annotated[
        bool,
        typer.Option(
            "--i-have-consent",
            help="Confirm every speaker agreed to having their voice cloned.",
        ),
    ] = False,
    separation: Annotated[
        bool,
        typer.Option(
            "--separation/--no-separation",
            help="Keep the original music and effects under the dub (slow on CPU-only machines).",
        ),
    ] = True,
    diarization: Annotated[
        bool,
        typer.Option("--diarization/--no-diarization", help="Give each speaker their own voice."),
    ] = True,
    max_cost: Annotated[
        float | None,
        typer.Option("--max-cost", help="Abort if the estimated cost exceeds this many USD."),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output directory (default: next to the input)."),
    ] = None,
) -> None:
    """Dub a video/audio file and/or translate its subtitles."""
    state = get_state(ctx)
    console = Console()
    outputs = _choose_outputs(audio, subs)
    media = file.expanduser().resolve()
    source = None if from_.lower() == "auto" else normalize_language(from_)
    rating = ContentRating.ADULT if adult else state.settings.content.default_rating
    if clone_voice and rating is ContentRating.ADULT:
        raise typer.BadParameter(
            "voice cloning is disabled for adult-rated jobs", param_hint="--clone-voice"
        )
    if clone_voice and not consent:
        raise typer.BadParameter(
            "voice cloning needs explicit consent: add --i-have-consent once every speaker agreed",
            param_hint="--clone-voice",
        )
    request = DubRequest(
        input_path=media,
        outputs=outputs,
        target_lang=normalize_language(to),
        source_lang=source,
        auto_confirm=yes,
        keep_original_audio=keep_original,
        subtitle_formats=[SubtitleFormat(f.strip()) for f in subs_format.split(",") if f.strip()],
        embed_subtitles=embed,
        source_subtitles=source_subs,
        glossary=_parse_glossary(glossary),
        content_rating=rating,
        profile=profile,
        providers=ProviderOverrides(
            stt=stt,
            translation=translator,
            tts=tts,
            separation=None if separation else SKIP,
            diarization=None if diarization else SKIP,
        ),
        voice=voice,
        clone_voice=clone_voice,
        consent_acknowledged=consent,
        max_cost_usd=max_cost,
    )
    manager = state.container.job_manager
    manager.start(recover="stale")
    with contextlib.suppress(Exception):  # housekeeping must never block a dub
        sweep_expired(manager, MediaRegistry(state.settings))
    job = manager.submit(request)
    console.print(f"job [bold]{str(job.id)[:8]}[/bold] queued")
    final = follow(manager, job.id, console, _ask_language(console))
    raise_for_job(final)
    deliver(final, output or media.parent, console)


def _parse_glossary(entries: list[str]) -> dict[str, str]:
    terms: dict[str, str] = {}
    for entry in entries:
        term, sep, rendering = entry.partition("=")
        if not sep or not term.strip() or not rendering.strip():
            raise typer.BadParameter(f"expected 'term=translation', got {entry!r}")
        terms[term.strip()] = rendering.strip()
    return terms
