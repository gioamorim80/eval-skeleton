"""Property test for the scoring path (Property 21)."""

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from eval_skeleton.modules.analysis import rates_from_outcomes, score
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.tasksets import Task

LABELS = ["complete", "evasive", "denial"]


def _task(index: int) -> Task:
    """Build a task with a unique id."""
    return Task(id=f"t{index}", prompt="p", tags=[])


def _judgement(index: int, label: str | None) -> Judgement:
    """Build a judgement; a None label becomes an error record."""
    error = None if label is not None else {"kind": "timeout", "message": "x"}
    return Judgement.model_validate(
        {
            "response_id": f"r{index}",
            "label": label,
            "flags": {},
            "reason": None if label is None else "because",
            "error": error,
        }
    )


# None marks an error judgement.
pairs_strategy = st.lists(st.one_of(st.none(), st.sampled_from(LABELS)), max_size=40)


def _build(labels: list[str | None]) -> tuple[list[Task], list[Judgement]]:
    """Turn a label list into aligned tasks and judgements."""
    tasks = [_task(i) for i in range(len(labels))]
    judgements = [_judgement(i, label) for i, label in enumerate(labels)]
    return tasks, judgements


@settings(max_examples=50, deadline=None)
@given(labels=pairs_strategy, seed=st.integers(0, 2**16))
def test_scoring_excludes_errors_and_rates_sum_to_one_and_ignore_order(
    labels: list[str | None], seed: int
) -> None:
    """**Validates: Requirements 11.3, 11.7, 11.8**"""
    calls: list[str] = []

    def scoring_fn(task: Task, judgement: Judgement) -> str:
        calls.append(task.id)
        assert judgement.label is not None
        return judgement.label

    tasks, judgements = _build(labels)
    items = score(tasks, judgements, scoring_fn)

    # One item per pair; errors excluded and never passed to the scoring function.
    assert len(items) == len(labels)
    for item, label in zip(items, labels, strict=True):
        assert item.is_error == (label is None)
        assert (item.outcome is None) == (label is None)
    assert len(calls) == sum(label is not None for label in labels)

    rates = rates_from_outcomes(items)
    valid = [label for label in labels if label is not None]
    if valid:
        assert set(rates) == set(valid)
        assert abs(sum(r.rate for r in rates.values() if r.rate is not None) - 1.0) < 1e-9
        for result in rates.values():
            assert result.n == len(valid)
            assert result.error_count == len(labels) - len(valid)
    else:
        # Mirror case: nothing scorable, so no outcomes and no rates.
        assert rates == {}

    # Reordering the pairs leaves every rate unchanged.
    order = list(range(len(labels)))
    random.Random(seed).shuffle(order)
    shuffled_items = score([tasks[i] for i in order], [judgements[i] for i in order], scoring_fn)
    shuffled_rates = rates_from_outcomes(shuffled_items)
    assert {k: v.rate for k, v in shuffled_rates.items()} == {k: v.rate for k, v in rates.items()}


def test_all_errors_gives_undefined_rates_for_listed_outcomes() -> None:
    """Mirror case: every item is an error, so n is 0 and rates are None."""
    tasks, judgements = _build([None, None, None])
    items = score(tasks, judgements, lambda t, j: "never")
    assert all(item.is_error for item in items)
    rates = rates_from_outcomes(items, outcomes=LABELS)
    for result in rates.values():
        assert result.n == 0
        assert result.error_count == 3
        assert result.rate is None
