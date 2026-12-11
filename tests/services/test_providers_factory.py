"""Translator chain construction: primary first, then every permitted fallback that is usable."""

from pathlib import Path
from typing import Any

import pytest

from scenshop.config.settings import Settings
from scenshop.domain.errors import ErrorCode, ProviderError
from scenshop.domain.hardware import Accelerator, FfmpegCapabilities, HardwareProfile
from scenshop.hardware.selection import ProviderChoice
from scenshop.services import providers_factory as pf

HW = HardwareProfile(
    system="X", machine="y", cpu_count=1, accelerators=[Accelerator.CPU],
    ffmpeg=FfmpegCapabilities(path="/f", ffprobe_path="/p"),
)  # fmt: skip


class Dummy:
    def __init__(self, name: str) -> None:
        self.name = name

    def translate(self, *a: Any, **k: Any) -> list[Any]:
        return []

    def shorten(self, *a: Any, **k: Any) -> None:
        return None


def patch_registry(monkeypatch: pytest.MonkeyPatch, broken: set[str]) -> None:
    def load(name: str) -> Any:
        def build(**_: Any) -> Dummy:
            if name in broken:
                raise ProviderError(f"{name} unavailable", code=ErrorCode.PROVIDER_UNAVAILABLE)
            return Dummy(name)

        return build

    monkeypatch.setattr(pf, "load_provider", load)


def test_chain_follows_selection_order_and_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_registry(monkeypatch, set())
    choice = ProviderChoice(
        name="anthropic-haiku", reason="r", fallbacks=["gemini-flash", "ollama"]
    )
    chain = pf._translator_chain(choice, Settings(data_dir=tmp_path), HW, 0.25)
    assert [m.translator.name for m in chain._members] == [
        "anthropic-haiku",
        "gemini-flash",
        "ollama",
    ]
    assert [m.allows_explicit for m in chain._members] == [False, False, True]
    assert [m.local for m in chain._members] == [False, False, True]
    assert chain.ledger.limit_usd == 0.25
    assert chain.name == "anthropic-haiku"


def test_unconfigured_fallbacks_are_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_registry(monkeypatch, {"gemini-flash"})
    choice = ProviderChoice(
        name="anthropic-haiku", reason="r", fallbacks=["gemini-flash", "ollama"]
    )
    chain = pf._translator_chain(choice, Settings(data_dir=tmp_path), HW, None)
    assert [m.translator.name for m in chain._members] == ["anthropic-haiku", "ollama"]


def test_a_broken_primary_is_reported_not_silently_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    patch_registry(monkeypatch, {"anthropic-haiku"})
    choice = ProviderChoice(name="anthropic-haiku", reason="r", fallbacks=["ollama"])
    with pytest.raises(ProviderError):
        pf._translator_chain(choice, Settings(data_dir=tmp_path), HW, None)
