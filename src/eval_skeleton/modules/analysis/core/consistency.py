"""Consistency score: how often all k samples of a task get the same label."""

from __future__ import annotations


def consistency_score(labels_by_task: dict[str, list[str | None]]) -> tuple[float | None, int]:
    """Return ``(score, error_task_count)`` for the labels of k samples per task.

    ``labels_by_task`` maps a task id to the labels of its k samples, with
    ``None`` standing for a sample whose judgement is an error. A task with any
    ``None`` sample leaves the denominator and is counted in ``error_task_count``.
    The score is the share of the remaining tasks whose labels are all identical,
    or ``None`` when no task remains (so callers never see a division by zero).
    A task with an empty label list has nothing that differs, so it counts as
    consistent.
    """
    error_tasks = 0
    kept = 0
    identical = 0
    for labels in labels_by_task.values():
        if any(label is None for label in labels):
            error_tasks += 1
            continue
        kept += 1
        if len(set(labels)) <= 1:
            identical += 1
    if kept == 0:
        return None, error_tasks
    return identical / kept, error_tasks
