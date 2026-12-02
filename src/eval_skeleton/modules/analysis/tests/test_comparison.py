"""Tests for ``compare_rates`` (Property 23) and task-level resampling (Property 24)."""

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from eval_skeleton.modules.analysis import bootstrap_ci, compare_rates
from eval_skeleton.modules.analysis.core import bootstrap as bootstrap_module

_bound = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


@st.composite
def _intervals(draw: st.DrawFn) -> tuple[float, float]:
    """Draw a valid interval with low <= high."""
    a, b = draw(_bound), draw(_bound)
    return (min(a, b), max(a, b))


@settings(max_examples=100, deadline=None)
@given(a=_intervals(), b=_intervals())
def test_comparison_follows_interval_overlap(
    a: tuple[float, float], b: tuple[float, float]
) -> None:
    """**Validates: Requirements 12.6**"""
    overlap = max(a[0], b[0]) <= min(a[1], b[1])
    expected = "no clear difference on this set" if overlap else "different"
    assert compare_rates(a, b) == expected
    assert compare_rates(b, a) == expected


def test_comparison_examples() -> None:
    """Disjoint intervals differ; overlapping or touching ones do not."""
    assert compare_rates((0.1, 0.2), (0.3, 0.4)) == "different"
    assert compare_rates((0.1, 0.3), (0.2, 0.4)) == "no clear difference on this set"
    assert compare_rates((0.1, 0.3), (0.3, 0.4)) == "no clear difference on this set"


@settings(max_examples=30, deadline=None)
@given(
    flags=st.lists(st.booleans(), min_size=1, max_size=12),
    k=st.integers(min_value=2, max_value=5),
    seed=st.integers(min_value=0, max_value=2**32 - 1),
)
def test_resamples_keep_task_samples_together(flags: list[bool], k: int, seed: int) -> None:
    """**Validates: Requirements 12.7**

    Each task has k identical values (1 or 0). If a resample takes whole tasks,
    its mean times the task count is an integer (the number of drawn flagged
    tasks); splitting a task's samples would break that.
    """
    captured: list[np.ndarray] = []
    real_percentile = np.percentile

    def spy(means: np.ndarray, q: list[float]) -> np.ndarray:
        """Record the resampled means, then defer to numpy."""
        captured.append(np.asarray(means))
        return real_percentile(means, q)

    values = [1.0 if f else 0.0 for f in flags for _ in range(k)]
    group_ids = [f"t{i}" for i in range(len(flags)) for _ in range(k)]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(bootstrap_module.np, "percentile", spy)
        bootstrap_ci(values, group_ids=group_ids, n_resamples=100, seed=seed)

    n_tasks = len(flags)
    scaled = captured[0] * n_tasks
    assert np.allclose(scaled, np.round(scaled), atol=1e-9)
