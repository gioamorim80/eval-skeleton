"""Percentile bootstrap intervals and interval-overlap comparison.

Resampling is at the task level: when ``group_ids`` is given, all samples of a
task enter or leave a resample together (Requirement 12.7).
"""

from __future__ import annotations

import numpy as np

N_RESAMPLES = 2000
LOWER_PERCENTILE = 2.5
UPPER_PERCENTILE = 97.5
DIFFERENT = "different"
NO_CLEAR_DIFFERENCE = "no clear difference on this set"


def _canonical_groups(
    values: list[float], group_ids: list[str] | None
) -> tuple[np.ndarray, np.ndarray]:
    """Return per-group value sums and counts in canonical order.

    Groups are sorted by id and values by value inside a group, so the order in
    which the caller passes items never changes the interval. Without
    ``group_ids`` every value is its own group.
    """
    if group_ids is None:
        ordered = np.sort(np.asarray(values, dtype=float))
        return ordered, np.ones(len(ordered))
    by_group: dict[str, list[float]] = {}
    for gid, value in zip(group_ids, values, strict=True):
        by_group.setdefault(gid, []).append(float(value))
    sums = []
    counts = []
    for gid in sorted(by_group):
        members = sorted(by_group[gid])
        sums.append(float(np.sum(members)))
        counts.append(float(len(members)))
    return np.asarray(sums), np.asarray(counts)


def bootstrap_ci(
    values: list[float],
    *,
    group_ids: list[str] | None = None,
    n_resamples: int = N_RESAMPLES,
    seed: int = 0,
) -> tuple[float, float]:
    """Return the 95% percentile bootstrap interval of the mean of ``values``.

    Groups (tasks) are drawn with replacement ``n_resamples`` times using a
    generator seeded with ``seed``, and every value of a drawn group is
    included. The bounds are the 2.5th and 97.5th percentiles of the resampled
    means, widened if needed to contain the point estimate (the mean) so that
    ``low <= mean <= high`` always holds.

    Raises:
        ValueError: if ``values`` is empty, ``n_resamples`` is below 1, or
            ``group_ids`` has a different length than ``values``.
    """
    if not values:
        raise ValueError("bootstrap_ci needs at least one value")
    if n_resamples < 1:
        raise ValueError("n_resamples must be at least 1")
    if group_ids is not None and len(group_ids) != len(values):
        raise ValueError("group_ids must have the same length as values")

    sums, counts = _canonical_groups(values, group_ids)
    n_groups = len(sums)
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, n_groups, size=(n_resamples, n_groups))
    means = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)
    low, high = np.percentile(means, [LOWER_PERCENTILE, UPPER_PERCENTILE])
    point = float(sums.sum() / counts.sum())
    return min(float(low), point), max(float(high), point)


def compare_rates(a: tuple[float, float], b: tuple[float, float]) -> str:
    """Compare two intervals; they differ only if they do not overlap.

    Intervals that touch at one point count as overlapping. Returns
    ``"different"`` or ``"no clear difference on this set"``.
    """
    if a[1] < b[0] or b[1] < a[0]:
        return DIFFERENT
    return NO_CLEAR_DIFFERENCE
