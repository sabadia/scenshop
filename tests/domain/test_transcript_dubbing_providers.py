import pytest
from pydantic import ValidationError

from scenshop.domain.dubbing import DubUnit
from scenshop.domain.hardware import Accelerator, GpuInfo, HardwareProfile
from scenshop.domain.providers import BY_NAME, CATALOG, ProviderKind, providers_of
from scenshop.domain.transcript import Segment, Transcript, Word


def test_word_and_segment_ordering() -> None:
    with pytest.raises(ValidationError):
        Word(text="a", start=2.0, end=1.0)
    with pytest.raises(ValidationError):
        Segment(id=0, start=2.0, end=1.0, text="a")


def test_transcript_text() -> None:
    t = Transcript(
        language="en",
        segments=[
            Segment(id=0, start=0, end=1, text=" Hello "),
            Segment(id=1, start=1, end=2, text="there"),
        ],
    )
    assert t.text == "Hello there"
    assert t.segments[0].duration == 1


def test_dub_unit_budget() -> None:
    u = DubUnit(id=0, start=1.0, end=3.0, budget_end=4.5, text="x")
    assert u.duration == 2.0
    assert u.budget == 3.5
    with pytest.raises(ValidationError):
        DubUnit(id=0, start=1.0, end=3.0, budget_end=2.0, text="x")


def test_catalog_names_unique_and_indexed() -> None:
    names = [p.name for p in CATALOG]
    assert len(names) == len(set(names))
    assert set(BY_NAME) == set(names)


def test_cloud_providers_not_explicit_by_default() -> None:
    # ADR 0006: cloud providers stay disallowed until their policy is reviewed.
    for p in CATALOG:
        if not p.local:
            assert not p.allows_explicit_content, p.name


def test_every_kind_has_a_local_explicit_capable_provider() -> None:
    for kind in ProviderKind:
        assert any(p.local and p.allows_explicit_content for p in providers_of(kind)), kind


def test_commercial_defaults() -> None:
    assert all(p.commercial_ok for p in CATALOG)
    assert "f5-tts" not in BY_NAME
    assert "xtts" not in BY_NAME


def test_preferred_accelerator() -> None:
    cpu = HardwareProfile(system="Linux", machine="x86_64", cpu_count=4)
    assert cpu.preferred_accelerator == Accelerator.CPU
    gpu = HardwareProfile(
        system="Linux",
        machine="x86_64",
        cpu_count=4,
        accelerators=[Accelerator.CUDA, Accelerator.CPU],
        gpus=[GpuInfo(name="RTX", vram_mb=12000, backend=Accelerator.CUDA)],
    )
    assert gpu.preferred_accelerator == Accelerator.CUDA
    assert gpu.vram_mb == 12000
