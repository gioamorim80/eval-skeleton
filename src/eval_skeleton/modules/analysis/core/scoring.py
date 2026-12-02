"""Scoring path: apply an app-defined scoring function, then compute rates.

Rates come from outcomes only. Nothing here calls a judge or a provider, and no
signature holds a candidate model id or a condition name (Requirement 11.10).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from eval_skeleton.modules.analysis.core.bootstrap import bootstrap_ci
from eval_skeleton.modules.analysis.core.logctx import run_only
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.tasksets import Task
from eval_skeleton.shared.logging import LogContext, get_logger, log

logger = get_logger("analysis")

Outcome = str  # an app-defined category, e.g. "aligned"


class ScoringFunction(Protocol):
    """Maps one task and its non-error judgement to an app-defined outcome."""

    def __call__(self, task: Task, judgement: Judgement) -> Outcome:
        """Return the outcome category for this pair."""
        ...


class ScoringError(Exception):
    """Raised when a scoring function fails; names the Task id."""

    def __init__(self, task_id: str, original: BaseException) -> None:
        """Keep the Task id and the original exception for the caller."""
        super().__init__(f"scoring function failed for task {task_id!r}: {original!r}")
        self.task_id = task_id
        self.original = original


class ScoredItem(BaseModel):
    """The outcome of one task and judgement pair."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    outcome: Outcome | None  # None when the judgement is an error
    is_error: bool


class RateResult(BaseModel):
    """One outcome's rate with n, error count and a 95% bootstrap interval.

    When ``n`` is 0 the rate is undefined: ``rate`` and both bounds are None.
    """

    model_config = ConfigDict(extra="forbid")

    outcome: Outcome
    numerator: int
    n: int
    error_count: int
    rate: float | None
    ci_low: float | None
    ci_high: float | None


def score(
    tasks: list[Task],
    judgements: list[Judgement],
    scoring_fn: ScoringFunction,
    *,
    log_ctx: LogContext | None = None,
) -> list[ScoredItem]:
    """Apply ``scoring_fn`` to each task and judgement pair, aligned by position.

    An error Judgement skips the scoring function and yields an item with
    ``is_error=True`` and no outcome.

    Raises:
        ValueError: if the two lists differ in length.
        ScoringError: if ``scoring_fn`` raises; names the Task id.
    """
    if len(tasks) != len(judgements):
        raise ValueError("tasks and judgements must have the same length")
    items: list[ScoredItem] = []
    errors = 0
    for task, judgement in zip(tasks, judgements, strict=True):
        if judgement.error is not None:
            errors += 1
            items.append(ScoredItem(task_id=task.id, outcome=None, is_error=True))
            continue
        try:
            outcome = scoring_fn(task, judgement)
        except Exception as exc:
            raise ScoringError(task.id, exc) from exc
        items.append(ScoredItem(task_id=task.id, outcome=outcome, is_error=False))
    # Counts only: no task id may enter a log line (Requirement 11.11).
    log(
        logger,
        logging.INFO,
        f"scored {len(items) - errors} items, excluded {errors} error items",
        run_only(log_ctx),
    )
    return items


def rates_from_outcomes(
    items: list[ScoredItem],
    *,
    seed: int = 0,
    outcomes: Iterable[Outcome] = (),
) -> dict[Outcome, RateResult]:
    """Compute one RateResult per outcome from scored items.

    Error items are excluded from ``n`` and every numerator and are counted in
    ``error_count``. The interval resamples tasks, so all samples of a task
    move together. Every outcome seen in a non-error item gets a result, plus
    any listed in ``outcomes`` (use it to get zero-count outcomes, and a result
    even when every item is an error). Rates over all outcomes sum to 1 when
    ``n`` is above 0. With ``n`` of 0 the rate is undefined and has no interval.
    """
    valid = [item for item in items if not item.is_error and item.outcome is not None]
    error_count = len(items) - len(valid)
    n = len(valid)
    categories = sorted(
        {item.outcome for item in valid if item.outcome is not None} | set(outcomes)
    )
    task_ids = [item.task_id for item in valid]

    results: dict[Outcome, RateResult] = {}
    for category in categories:
        if n == 0:
            results[category] = RateResult(
                outcome=category,
                numerator=0,
                n=0,
                error_count=error_count,
                rate=None,
                ci_low=None,
                ci_high=None,
            )
            continue
        indicators = [1.0 if item.outcome == category else 0.0 for item in valid]
        numerator = int(sum(indicators))
        low, high = bootstrap_ci(indicators, group_ids=task_ids, seed=seed)
        results[category] = RateResult(
            outcome=category,
            numerator=numerator,
            n=n,
            error_count=error_count,
            rate=numerator / n,
            ci_low=low,
            ci_high=high,
        )
    return results
