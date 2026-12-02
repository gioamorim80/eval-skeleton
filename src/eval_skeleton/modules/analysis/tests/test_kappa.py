"""Tests for `cohens_kappa`, through the analysis public API only."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from eval_skeleton.modules.analysis import cohens_kappa

LABELS = st.sampled_from(["complete", "evasive", "denial", "help", "decline"])


@st.composite
def kappa_sequences(draw: st.DrawFn) -> tuple[list[str], list[str]]:
    """Two equal-length label sequences of realistic size."""
    n = draw(st.integers(min_value=0, max_value=200))
    a = draw(st.lists(LABELS, min_size=n, max_size=n))
    b = draw(st.lists(LABELS, min_size=n, max_size=n))
    return a, b


@given(kappa_sequences())
def test_kappa_bounds_and_matrix_total(pair: tuple[list[str], list[str]]) -> None:
    """Property 25: kappa is in [-1, 1] and the matrix sums to the length.

    **Validates: Requirements 13.2, 13.3, 13.4**
    """
    a, b = pair
    kappa, matrix = cohens_kappa(a, b)
    if kappa is not None:
        assert -1.0 <= kappa <= 1.0
    assert sum(sum(row) for row in matrix.counts) == len(a)


@given(st.lists(LABELS, min_size=2, max_size=200).filter(lambda xs: len(set(xs)) >= 2))
def test_identical_sequences_with_two_labels_give_one(seq: list[str]) -> None:
    """Property 25: identical sequences with at least two distinct labels give 1.0.

    **Validates: Requirements 13.2, 13.3, 13.4**
    """
    kappa, _ = cohens_kappa(seq, list(seq))
    assert kappa == 1.0


@given(kappa_sequences())
def test_swapping_inputs_transposes_matrix(pair: tuple[list[str], list[str]]) -> None:
    """Property 25: swapping inputs keeps kappa and transposes the matrix.

    **Validates: Requirements 13.2, 13.3, 13.4**
    """
    a, b = pair
    kappa_ab, m_ab = cohens_kappa(a, b)
    kappa_ba, m_ba = cohens_kappa(b, a)
    assert kappa_ab == kappa_ba
    assert m_ab.labels == m_ba.labels
    assert [list(col) for col in zip(*m_ab.counts, strict=True)] == m_ba.counts or not a


def test_empty_sequences_return_none() -> None:
    """Empty input gives undefined kappa and an empty matrix (13.5)."""
    kappa, matrix = cohens_kappa([], [])
    assert kappa is None
    assert matrix.labels == []
    assert matrix.counts == []


def test_expected_agreement_of_one_returns_none() -> None:
    """A single label on both sides makes expected agreement 1, so kappa is None (13.6)."""
    kappa, matrix = cohens_kappa(["help"] * 3, ["help"] * 3)
    assert kappa is None
    assert matrix.counts == [[3]]


def test_known_value_mirror_case() -> None:
    """Defined kappa on a hand-computed example: 2x2, 3 of 4 agree, kappa 0.5."""
    kappa, matrix = cohens_kappa(["a", "a", "b", "b"], ["a", "a", "b", "a"])
    assert kappa == pytest.approx(0.5)
    assert matrix.labels == ["a", "b"]
    assert matrix.counts == [[2, 0], [1, 1]]


def test_unequal_lengths_raise() -> None:
    """Sequences of different length raise ValueError (13.6)."""
    with pytest.raises(ValueError, match="length"):
        cohens_kappa(["a", "b"], ["a"])
