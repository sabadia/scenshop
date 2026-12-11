"""System report behind ``scenshop doctor`` and ``GET /v1/system``."""

import json
import platform
import shutil
import zipfile
from pathlib import Path

from pydantic import BaseModel

from scenshop import __version__
from scenshop.config.settings import KEY_FIELDS, Settings
from scenshop.domain.hardware import HardwareProfile
from scenshop.domain.jobs import ContentRating, OutputSelection
from scenshop.domain.providers import CATALOG, ProviderKind
from scenshop.hardware.selection import (
    Context,
    ModuleCheck,
    Resolution,
    availability_problems,
    module_exists,
    resolve,
)


class ProviderStatus(BaseModel):
    name: str
    kind: ProviderKind
    display: str
    local: bool
    license: str
    available: bool
    problems: list[str] = []
    explicit_content_ok: bool
    supports_cloning: bool


class SystemReport(BaseModel):
    version: str
    python: str
    platform: str
    hardware: HardwareProfile
    data_dir: str
    keys: dict[str, bool]
    providers: list[ProviderStatus]
    defaults: dict[str, Resolution]  # "general" / "adult" -> what a dub+subs job would use
    issues: list[str] = []


def build_report(
    settings: Settings,
    hardware: HardwareProfile,
    *,
    has_module: ModuleCheck = module_exists,
    has_rubberband_cli: bool | None = None,
) -> SystemReport:
    if has_rubberband_cli is None:
        has_rubberband_cli = shutil.which("rubberband") is not None

    def ctx(rating: ContentRating) -> Context:
        return Context(
            hw=hardware,
            settings=settings,
            profile=settings.profile,
            rating=rating,
            has_module=has_module,
            has_rubberband_cli=has_rubberband_cli,
        )

    base = ctx(ContentRating.GENERAL)
    providers = []
    for info in CATALOG:
        problems = availability_problems(info, base)
        providers.append(
            ProviderStatus(
                name=info.name,
                kind=info.kind,
                display=info.display,
                local=info.local,
                license=info.license,
                available=not problems,
                problems=problems,
                explicit_content_ok=info.allows_explicit_content
                or info.name in settings.content.adult_allowed_cloud_providers,
                supports_cloning=info.supports_cloning,
            )
        )

    everything = OutputSelection(dub_audio=True, subtitles=True)
    issues: list[str] = []
    if not hardware.ffmpeg.available:
        issues.append("ffmpeg/ffprobe not found on PATH: install ffmpeg")
    elif not hardware.ffmpeg.has_loudnorm_filter:
        issues.append("ffmpeg lacks the loudnorm filter: loudness normalization unavailable")
    defaults = {
        "general": resolve(ctx(ContentRating.GENERAL), everything),
        "adult": resolve(ctx(ContentRating.ADULT), everything),
    }
    return SystemReport(
        version=__version__,
        python=platform.python_version(),
        platform=f"{hardware.system} {hardware.machine}",
        hardware=hardware,
        data_dir=str(settings.data_dir),
        keys={k: settings.has_key(k) for k in KEY_FIELDS},
        providers=providers,
        defaults=defaults,
        issues=issues,
    )


def write_bundle(report: SystemReport, settings: Settings, dest: Path) -> Path:
    """Zip a diagnostics bundle: report, redacted settings and JSON logs. No media, no text."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("report.json", report.model_dump_json(indent=2))
        zf.writestr("settings.json", json.dumps(settings.redacted(), indent=2))
        if settings.logs_dir.is_dir():
            for log in sorted(settings.logs_dir.glob("scenshop-*.log*")):
                zf.write(log, f"logs/{log.name}")
    return dest
