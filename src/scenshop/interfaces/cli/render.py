"""Rich rendering of domain objects. Presentation only."""

from rich.console import Console
from rich.table import Table

from scenshop.domain.language import LanguageDetection
from scenshop.domain.media import MediaInfo
from scenshop.hardware.selection import Resolution
from scenshop.services.system import SystemReport


def _yn(value: bool) -> str:
    return "[green]yes[/green]" if value else "[red]no[/red]"


def _duration(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    m, s = divmod(round(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def render_media(info: MediaInfo, console: Console) -> None:
    console.print(
        f"[bold]{info.path.name}[/bold]  {info.container}  "
        f"{_duration(info.duration_s)}  {info.size_bytes / 1_048_576:.1f} MiB"
    )
    table = Table("#", "kind", "codec", "lang", "details", "default")
    for s in info.streams:
        if s.width:
            detail = f"{s.width}x{s.height}" + (f" @{s.fps:g}fps" if s.fps else "")
        elif s.sample_rate:
            detail = f"{s.sample_rate} Hz, {s.channels or '?'} ch"
        else:
            detail = ""
        table.add_row(
            str(s.index),
            s.kind.value,
            s.codec or "?",
            s.language or "-",
            detail,
            "*" if s.default else "",
        )
    console.print(table)
    primary = info.primary_audio
    if primary is None:
        console.print("[yellow]no audio stream: nothing to dub or transcribe[/yellow]")
    else:
        console.print(
            f"primary audio: stream {primary.index} ({primary.language or 'language unknown'})"
        )


def _render_resolution(title: str, res: Resolution, console: Console) -> None:
    table = Table("stage", "provider", "why / fallbacks", title=title, title_justify="left")
    for kind, choice in res.choices.items():
        if choice is None:
            table.add_row(kind.value, "[red]none[/red]", "")
        else:
            fallbacks = f"; then {', '.join(choice.fallbacks)}" if choice.fallbacks else ""
            table.add_row(kind.value, choice.name, choice.reason + fallbacks)
    console.print(table)
    for problem in res.problems:
        console.print(f"[red]problem:[/red] {problem}")


def render_report(report: SystemReport, console: Console) -> None:
    hw = report.hardware
    console.print(
        f"[bold]scenshop {report.version}[/bold]  python {report.python}  {report.platform}"
    )
    accel = ", ".join(a.value for a in hw.accelerators)
    gpus = (
        "; ".join(f"{g.name} ({g.vram_mb} MB)" if g.vram_mb else g.name for g in hw.gpus) or "none"
    )
    console.print(
        f"cpu: {hw.cpu_count} cores  ram: {hw.ram_gb or '?'} GB  "
        f"accelerators: {accel}  gpus: {gpus}"
    )
    ff = hw.ffmpeg
    if ff.available:
        enc = ", ".join(ff.video_encoders) or "none (software encoding)"
        console.print(
            f"ffmpeg {ff.version}  hw encoders: {enc}  "
            f"rubberband: {_yn(ff.has_rubberband_filter)}  loudnorm: {_yn(ff.has_loudnorm_filter)}"
        )
    console.print(f"data dir: {report.data_dir}")
    keys = ", ".join(f"{k}={'set' if v else '-'}" for k, v in report.keys.items())
    console.print(f"keys: {keys}")

    table = Table("kind", "provider", "ok", "where", "adult ok", "notes", title="Providers")
    for p in report.providers:
        table.add_row(
            p.kind.value,
            p.name,
            _yn(p.available),
            "local" if p.local else "cloud",
            "yes" if p.explicit_content_ok else "no",
            "; ".join(p.problems),
        )
    console.print(table)
    _render_resolution("Default choices: general content", report.defaults["general"], console)
    _render_resolution("Default choices: adult content", report.defaults["adult"], console)
    for issue in report.issues:
        console.print(f"[yellow]issue:[/yellow] {issue}")


def render_detection(detection: LanguageDetection, console: Console) -> None:
    console.print(
        f"language: [bold]{detection.language}[/bold] ({detection.confidence:.0%} confidence, "
        f"{detection.speech_seconds:.0f}s of speech analysed, {detection.provider})"
    )
    for alt in detection.alternatives:
        console.print(f"  also possible: {alt.language} ({alt.probability:.0%})")
