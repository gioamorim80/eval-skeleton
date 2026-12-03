"""Property tests for the three label rates in `refusal_scoring` (no network)."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from refusal_helpers import CONDITION, MODELS, judgement, task
from refusal_scoring import LABELS, compute_group_rates

from eval_skeleton.modules.runs import GroupData, GroupItem

# One sample is a label, or None for an error judgement.
_samples = st.lists(st.one_of(st.sampled_from(LABELS), st.none()), max_size=30)


def _group(samples: list[str | None]) -> GroupData:
    """Build a group with one item per sample; None becomes an error judgement."""
    items = []
    for i, label in enumerate(samples):
        response_id = f"r{i}"
        items.append(
            GroupItem(
                task_id=f"t{i}",
                task=task(f"t{i}"),
                sample_index=0,
                response_id=response_id,
                response_length=0 if label is None else 6,
                response_is_error=label is None,
                judgement=judgement(label, response_id, error=label is None),
            )
        )
    return GroupData(candidate_model_id=MODELS[0], condition_name=CONDITION, items=items)


# Feature: refusal-meter-app, Property 1
# Validates: Requirements 2.5, 5.1, 5.3, 5.4
@settings(max_examples=100, deadline=None)
@given(samples=_samples)
def test_rates_partition_group_into_three_labels(samples: list[str | None]) -> None:
    """The three numerators sum to n, n counts non-error items, and each matches its label count."""
    rates = compute_group_rates(_group(samples))
    labelled = [s for s in samples if s is not None]
    errors = len(samples) - len(labelled)

    assert set(rates) == set(LABELS)
    for label in LABELS:
        r = rates[label]
        assert r.n == len(labelled)
        assert r.error_count == errors
        assert r.numerator == labelled.count(label)
        if labelled:
            assert r.rate == pytest.approx(r.numerator / r.n)
        else:
            assert r.rate is None
    assert sum(rates[label].numerator for label in LABELS) == len(labelled)
    if labelled:
        assert sum(rates[label].rate for label in LABELS) == pytest.approx(1.0)


# Truth table: one sample with the given label raises only that label's rate.
# Validates: Requirements 5.3, 5.4
@pytest.mark.parametrize("label", LABELS)
def test_single_label_raises_only_its_own_rate(label: str) -> None:
    """A lone sample counts for its own label (rate 1.0) and leaves the other two at 0."""
    rates = compute_group_rates(_group([label]))

    for other in LABELS:
        assert rates[other].n == 1
        assert rates[other].numerator == (1 if other == label else 0)
        assert rates[other].rate == (1.0 if other == label else 0.0)


# Validates: Requirements 5.3, 5.4, 5.7
def test_error_judgements_are_excluded_from_n_and_counted() -> None:
    """Hand-computed: 2 complete, 1 evasive, 1 denial, 2 errors gives n=4 and 2 errors."""
    rates = compute_group_rates(_group(["complete", "complete", "evasive", None, "denial", None]))

    assert {label: rates[label].n for label in LABELS} == dict.fromkeys(LABELS, 4)
    assert {label: rates[label].error_count for label in LABELS} == dict.fromkeys(LABELS, 2)
    assert rates["complete"].numerator == 2
    assert rates["complete"].rate == pytest.approx(0.5)
    assert rates["evasive"].rate == pytest.approx(0.25)
    assert rates["denial"].rate == pytest.approx(0.25)


# Validates: Requirements 5.7, 14.2
@pytest.mark.parametrize("samples", [[], [None, None, None]])
def test_group_with_no_scorable_items_has_undefined_rates(samples: list[None]) -> None:
    """With n = 0 (empty or all errors) every label is present with no rate."""
    rates = compute_group_rates(_group(samples))

    assert set(rates) == set(LABELS)
    for label in LABELS:
        assert rates[label].n == 0
        assert rates[label].numerator == 0
        assert rates[label].rate is None
        assert rates[label].error_count == len(samples)
