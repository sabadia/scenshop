import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from scenshop.eval.metrics import normalize_words, percentile, tonal_share, wer

words = st.lists(st.sampled_from(["a", "b", "cat", "dog", "hola", "mundo"]), max_size=12)


def test_normalize_ignores_case_punctuation_and_accents() -> None:
    assert normalize_words("¡Hola, Mundo! Cómo estás?") == ["hola", "mundo", "como", "estas"]


def test_wer_examples() -> None:
    assert wer("the cat sat", "the cat sat") == 0
    assert wer("the cat sat", "the dog sat") == pytest.approx(1 / 3)  # substitution
    assert wer("the cat sat", "the sat") == pytest.approx(1 / 3)  # deletion
    assert wer("the cat", "the big cat") == pytest.approx(1 / 2)  # insertion
    assert wer("", "") == 0
    assert wer("", "extra") == 1
    assert wer("Hoy, vamos", "hoy vamos") == 0  # formatting is not an error


@given(words, words)
def test_wer_properties(a: list[str], b: list[str]) -> None:
    ref, hyp = " ".join(a), " ".join(b)
    assert wer(ref, ref) == 0
    assert wer(ref, hyp) >= 0
    if a:
        assert wer(ref, hyp) <= max(len(a), len(b)) / len(a)  # never worse than all-edits


def test_percentile_is_nearest_rank() -> None:
    values = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    assert percentile(values, 95) == 1.0
    assert percentile(values, 50) == 0.5
    assert percentile([], 95) == 0.0
    assert percentile([2.0], 95) == 2.0


def test_tonal_share_finds_a_pure_tone_and_not_noise() -> None:
    rate = 16000
    t = np.arange(rate) / rate
    tone = np.sin(2 * np.pi * 440 * t)
    assert tonal_share(tone, rate, [440.0]) > 0.95
    assert tonal_share(tone, rate, [1000.0]) < 0.01
    noise = np.random.default_rng(0).standard_normal(rate)
    assert tonal_share(noise, rate, [440.0]) < 0.05
    assert tonal_share(np.array([]), rate, [440.0]) == 0.0
