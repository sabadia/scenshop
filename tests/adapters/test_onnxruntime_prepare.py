"""``prepare_onnxruntime`` lets onnxruntime-gpu find the CUDA libraries the venv ships."""

import sys
import types

import pytest

from scenshop.adapters._optional import prepare_onnxruntime


def _fake_runtime(
    monkeypatch: pytest.MonkeyPatch, providers: list[str], *, has_preload: bool = True
) -> list[str]:
    calls: list[str] = []
    module = types.ModuleType("onnxruntime")
    vars(module)["get_available_providers"] = lambda: providers
    if has_preload:
        vars(module)["preload_dlls"] = lambda: calls.append("preload")
    monkeypatch.setitem(sys.modules, "onnxruntime", module)
    return calls


def test_preloads_when_the_cuda_provider_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_runtime(monkeypatch, ["CUDAExecutionProvider", "CPUExecutionProvider"])
    prepare_onnxruntime()
    assert calls == ["preload"]


def test_does_nothing_on_a_cpu_build(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_runtime(monkeypatch, ["CPUExecutionProvider"])
    prepare_onnxruntime()
    assert calls == []


def test_an_old_runtime_without_preload_is_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_runtime(monkeypatch, ["CUDAExecutionProvider"], has_preload=False)
    prepare_onnxruntime()


def test_a_failing_preload_never_fails_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> None:
        msg = "libcudnn.so.9 not found"
        raise OSError(msg)

    module = types.ModuleType("onnxruntime")
    vars(module).update(
        get_available_providers=lambda: ["CUDAExecutionProvider"], preload_dlls=boom
    )
    monkeypatch.setitem(sys.modules, "onnxruntime", module)
    prepare_onnxruntime()


def test_a_machine_without_onnxruntime_is_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "onnxruntime", None)  # makes the import raise ImportError
    prepare_onnxruntime()
