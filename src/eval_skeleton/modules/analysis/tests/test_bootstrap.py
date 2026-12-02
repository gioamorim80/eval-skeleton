"""Tests for ``bootstrap_ci`` (Property 22)."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from eval_skeleton.modules.analysis import bootstrap_ci

_unit_values = st.lists(
    st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    min_size=1,
    max_size=30,
)
_seeds = st.integers(min_value=0, max_value=2**32 - 1)
# Few resamples keep the property fast; the guarantees do not depend on the count.
_FAST = 200


@settings(max_examples=50, deadline=None)
@given(values=_unit_values, seed=_seeds)
def test_interval_brackets_point_estimate_within_unit_range(values: list[float], seed: int) -> None:
    """**Validates: Requirements 12.2, 12.3**"""
    low, high = bootstrap_ci(values, n_resamples=_FAST, seed=seed)
    point = sum(values) / len(values)
    tolerance = 1e-9
    assert low <= point + tolerance
    assert point <= high + tolerance
    assert -tolerance <= low <= high <= 1.0 + tolerance


@settings(max_examples=50, deadline=None)
@given(
    value=st.floats(min_value=0.0, max_value=1.0, allow_nan=False),
    n=st.integers(min_value=1, max_value=30),
    seed=_seeds,
)
def test_identical_values_give_a_point_interval(value: float, n: int, seed: int) -> None:
    """**Validates: Requirements 12.4**"""
    low, high = bootstrap_ci([value] * n, n_resamples=_FAST, seed=seed)
    assert low == pytest.approx(high, abs=1e-9)
    assert low == pytest.approx(value, abs=1e-9)


@settings(max_examples=50, deadline=None)
@given(values=_unit_values, seed=_seeds)
def test_same_inputs_and_seed_give_identical_interval(values: list[float], seed: int) -> None:
    """**Validates: Requirements 12.5**"""
    first = bootstrap_ci(values, n_resamples=_FAST, seed=seed)
    second = bootstrap_ci(values, n_resamples=_FAST, seed=seed)
    assert first == second


def test_empty_list_raises_value_error() -> None:
    """An empty list has no interval, so it raises ``ValueError``."""
    with pytest.raises(ValueError):
        bootstrap_ci([])
