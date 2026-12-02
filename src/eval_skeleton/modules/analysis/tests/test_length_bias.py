"""Tests for `length_bias`, through the analysis public API only."""

from __future__ import annotations

import math
import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from eval_skeleton.modules.analysis import length_bias

LABEL_SET = ["complete", "evasive", "denial"]


@st.composite
def length_data(draw: st.DrawFn) -> tuple[list[float], list[str]]:
    """Equal-length integer-valued lengths and labels from LABEL_SET."""
    n = draw(st.integers(min_value=0, max_value=60))
    lengths = draw(st.lists(st.integers(0, 5000), min_size=n, max_size=n))
    labels = draw(st.lists(st.sampled_from(LABEL_SET), min_size=n, max_size=n))
    return [float(x) for x in lengths], labels


@given(length_data())
def test_r_bounded_and_flag_matches(data: tuple[list[float], list[str]]) -> None:
    """Property 27: |r| <= 1 and flagged iff some |r| > 0.3.

    **Validates: Requirements 14.2, 14.3, 14.4, 14.7, 24.19**
    """
    lengths, labels = data
    result = length_bias(lengths, labels, LABEL_SET)
    assert list(result) == LABEL_SET
    rs = [x.r for x in result.values() if x.r is not None]
    assert all(abs(r) <= 1 + 1e-9 for r in rs)
    expected = any(abs(r) > 0.3 for r in rs)
    assert all(x.flagged == expected for x in result.values())
    for x in result.values():
        assert x.r is None or math.isfinite(x.r)
        assert x.mean_length is None or math.isfinite(x.mean_length)


@given(
    length_data(),
    st.integers(1, 20),
    st.integers(-1000, 1000),
    st.randoms(use_true_random=False),
)
def test_affine_invariant_and_order_independent(
    data: tuple[list[float], list[str]], a: int, b: int, rnd: random.Random
) -> None:
    """Property 28: affine maps and reordering leave r, None-ness, flag unchanged.

    **Validates: Requirements 14.5, 14.8, 14.9**
    """
    lengths, labels = data
    base = length_bias(lengths, labels, LABEL_SET)

    scaled = length_bias([a * x + b for x in lengths], labels, LABEL_SET)
    for label in LABEL_SET:
        assert (base[label].r is None) == (scaled[label].r is None)
        if base[label].r is not None:
            assert scaled[label].r == pytest.approx(base[label].r, abs=1e-9)

    order = list(range(len(lengths)))
    rnd.shuffle(order)
    shuffled = length_bias([lengths[i] for i in order], [labels[i] for i in order], LABEL_SET)
    for label in LABEL_SET:
        assert (base[label].r is None) == (shuffled[label].r is None)
        if base[label].r is not None:
            assert shuffled[label].r == pytest.approx(base[label].r, abs=1e-9)
        assert shuffled[label].count == base[label].count
        if base[label].mean_length is None:
            assert shuffled[label].mean_length is None
        else:
            assert shuffled[label].mean_length == pytest.approx(base[label].mean_length, abs=1e-9)
        assert shuffled[label].flagged == base[label].flagged


def test_worked_example() -> None:
    """Hand-computed r for two labels: lengths 1,2,3,4 with labels a,a,b,b."""
    result = length_bias([1, 2, 3, 4], ["a", "a", "b", "b"], ["a", "b"])
    # Point-biserial: (M1-M0)/s * sqrt(p*q), s population sd = sqrt(1.25).
    expected = 2 / math.sqrt(1.25) * 0.5
    assert result["b"].r == pytest.approx(expected)
    assert result["a"].r == pytest.approx(-expected)
    assert result["a"].count == 2
    assert result["a"].mean_length == 1.5
    assert result["b"].mean_length == 3.5


def test_flagged_case() -> None:
    """A strong length/label link flags every result."""
    result = length_bias(
        [10, 12, 500, 520], ["denial", "denial", "complete", "complete"], LABEL_SET
    )
    assert all(x.flagged for x in result.values())
    assert abs(result["complete"].r) > 0.3  # type: ignore[arg-type]


def test_mirror_case_not_flagged() -> None:
    """Every |r| at most 0.3 leaves flagged false."""
    lengths = [1, 2, 3, 4, 4, 3, 2, 1]
    labels = ["a", "a", "a", "a", "b", "b", "b", "b"]
    result = length_bias(lengths, labels, ["a", "b"])
    assert result["a"].r == pytest.approx(0.0, abs=1e-12)
    assert not any(x.flagged for x in result.values())


def test_undefined_cases_return_none_not_nan() -> None:
    """Empty data, absent labels, a single label and constant lengths give None."""
    empty = length_bias([], [], LABEL_SET)
    assert all(x.count == 0 and x.r is None and x.mean_length is None for x in empty.values())
    assert not any(x.flagged for x in empty.values())

    only_one = length_bias([1, 2, 3], ["denial"] * 3, LABEL_SET)
    assert all(x.r is None for x in only_one.values())
    assert only_one["denial"].mean_length == 2.0
    assert only_one["complete"].mean_length is None

    constant = length_bias([7, 7, 7, 7], ["complete", "complete", "denial", "denial"], LABEL_SET)
    assert all(x.r is None for x in constant.values())
    assert not any(x.flagged for x in constant.values())

    single = length_bias([5], ["complete"], LABEL_SET)
    assert all(x.r is None for x in single.values())


def test_invalid_inputs_raise() -> None:
    """Length mismatch and unknown labels raise ValueError."""
    with pytest.raises(ValueError):
        length_bias([1, 2], ["complete"], LABEL_SET)
    with pytest.raises(ValueError):
        length_bias([1], ["other"], LABEL_SET)
