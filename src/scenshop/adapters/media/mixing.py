"""ffmpeg filter graphs for the dub mix. Pure string builders, so they are unit-testable."""

from pathlib import Path

from scenshop.domain.audio import TimelineClip

RATE = 48000
BATCH = 48  # clips per ffmpeg invocation; keeps us far below the open-file limit (256 on macOS)
MUTE_DB = -60.0  # a bleed at or below this removes the original vocals inside dub windows
GATE_MERGE_S = 0.05


def merge_windows(
    windows: list[tuple[float, float]], *, gap_s: float = GATE_MERGE_S
) -> list[tuple[float, float]]:
    """Sort, drop empty windows and merge those closer than ``gap_s`` (shorter filter graphs)."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(w for w in windows if w[1] > w[0]):
        start = max(start, 0.0)
        if merged and start - merged[-1][1] <= gap_s:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def gate_expression(windows: list[tuple[float, float]]) -> str:
    """ffmpeg ``enable`` expression that is true inside any window."""
    return "+".join(f"between(t,{s:.3f},{e:.3f})" for s, e in windows)


def batches(clips: list[TimelineClip], size: int = BATCH) -> list[list[TimelineClip]]:
    return [clips[i : i + size] for i in range(0, len(clips), size)]


def bus_graph(clips: list[TimelineClip]) -> str:
    """Place each clip at its start time on a mono timeline and sum them (no auto-normalising)."""
    parts = []
    for i, clip in enumerate(clips):
        delay_ms = max(round(clip.start_s * 1000), 0)
        parts.append(
            f"[{i}:a]aresample={RATE},aformat=channel_layouts=mono,"
            f"volume={clip.gain_db:.2f}dB,adelay={delay_ms}:all=1[c{i}]"
        )
    labels = "".join(f"[c{i}]" for i in range(len(clips)))
    parts.append(f"{labels}amix=inputs={len(clips)}:normalize=0:duration=longest[bus]")
    return ";".join(parts)


def final_graph(
    *,
    n_buses: int,
    duration_s: float,
    has_background: bool,
    has_vocals: bool,
    windows: list[tuple[float, float]],
    bleed_db: float,
    duck: bool,
) -> tuple[str, int]:
    """Graph combining dub buses (inputs 0..n-1), then background and vocals.

    Returns ``(graph, input_count)``. Input order: buses, background?, vocals?.
    """
    d = f"{duration_s:.3f}"
    stereo = f"aresample={RATE},aformat=channel_layouts=stereo"
    parts: list[str] = []
    bus_labels = "".join(f"[{i}:a]" for i in range(n_buses))
    parts.append(
        f"{bus_labels}amix=inputs={n_buses}:normalize=0:duration=longest,"
        f"pan=stereo|c0=c0|c1=c0,apad=whole_dur={d}[dub]"
    )
    mix_inputs = ["[dubout]"]
    next_input = n_buses
    if has_background:
        bg = f"[{next_input}:a]{stereo}"
        next_input += 1
        if duck:
            parts.append("[dub]asplit=2[dubout][dubsc]")
            parts.append(f"{bg}[bgraw]")
            parts.append(
                "[bgraw][dubsc]sidechaincompress=threshold=0.04:ratio=6:attack=15:release=350[bg]"
            )
        else:
            parts.append("[dub]anull[dubout]")
            parts.append(f"{bg}[bg]")
        mix_inputs.append("[bg]")
    else:
        parts.append("[dub]anull[dubout]")
    if has_vocals:
        voc = f"[{next_input}:a]{stereo}"
        next_input += 1
        gate = merge_windows(windows)
        if gate:
            volume = 0.0 if bleed_db <= MUTE_DB else 10 ** (bleed_db / 20)
            voc += f",volume=volume={volume:.5f}:enable='{gate_expression(gate)}'"
        parts.append(f"{voc}[voc]")
        mix_inputs.append("[voc]")
    parts.append(
        f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:normalize=0:duration=longest,"
        f"alimiter=limit=0.95:level=disabled,atrim=end={d}[out]"
    )
    return ";".join(parts), next_input


def silence_input(duration_s: float) -> list[str]:
    return ["-f", "lavfi", "-t", f"{duration_s:.3f}", "-i", f"anullsrc=r={RATE}:cl=mono"]


def bus_path(work_dir: Path, index: int) -> Path:
    return work_dir / f"bus_{index:03d}.wav"
