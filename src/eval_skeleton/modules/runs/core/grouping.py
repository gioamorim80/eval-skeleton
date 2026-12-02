"""Group_Tables: one table per (Candidate_Model, Condition), built from analysis calls.

Pure apart from one run-level log line. `runs` calls only `consistency_score`
and `length_bias`, each on the plain lists of a single Group. It never calls
`score` or `rates_from_outcomes`, so no Rate or Bootstrap_Interval enters a
table (18.15, 20.15).
"""

import logging

from eval_skeleton.modules.analysis import consistency_score, length_bias
from eval_skeleton.modules.runs.core.groups import GroupData, GroupItem
from eval_skeleton.modules.runs.core.models import GroupTable
from eval_skeleton.modules.tasksets import Rubric
from eval_skeleton.shared.logging import LogContext, get_logger, log

_logger = get_logger("runs")


def _is_ok(item: GroupItem) -> bool:
    """Return True when the Response and its Judgement are both free of errors."""
    return (
        not item.response_is_error
        and item.judgement.error is None
        and item.judgement.label is not None
    )


def _build_table(group: GroupData, rubric: Rubric) -> GroupTable:
    """Build the GroupTable of one Group from plain lists; an empty Group gives zero counts."""
    ok_items = [item for item in group.items if _is_ok(item)]
    response_errors = sum(1 for item in group.items if item.response_is_error)
    # Counted only where the Response succeeded, so the three counts never overlap.
    judgement_errors = sum(
        1
        for item in group.items
        if not item.response_is_error
        and (item.judgement.error is not None or item.judgement.label is None)
    )

    # A task keeps its sample order; an errored sample is None so analysis drops the task.
    labels_by_task: dict[str, list[str | None]] = {}
    for item in group.items:
        label = item.judgement.label if _is_ok(item) else None
        labels_by_task.setdefault(item.task_id, []).append(label)
    consistency, error_tasks = consistency_score(labels_by_task)

    lengths = [float(item.response_length) for item in ok_items]
    labels = [item.judgement.label for item in ok_items if item.judgement.label is not None]
    bias = length_bias(lengths, labels, list(rubric.labels))

    return GroupTable(
        n=len(ok_items),
        response_error_count=response_errors,
        judgement_error_count=judgement_errors,
        consistency=consistency,
        consistency_error_task_count=error_tasks,
        length_bias=bias,
    )


def build_group_tables(
    groups: list[GroupData],
    rubric: Rubric,
    *,
    log_ctx: LogContext,
) -> dict[str, dict[str, GroupTable]]:
    """Return `{model id: {condition name: GroupTable}}` for the given Groups.

    Args:
        groups: The output of `split_groups`, one entry per config pair
            (an empty Group still gets a table).
        rubric: Supplies the closed label set for the length-bias report.
        log_ctx: Run-level logging context.

    Returns:
        Nested mappings, so ids or names containing any delimiter stay
        unambiguous. Each table holds counts, consistency and length bias only.
    """
    tables: dict[str, dict[str, GroupTable]] = {}
    for group in groups:
        tables.setdefault(group.candidate_model_id, {})[group.condition_name] = _build_table(
            group, rubric
        )
    log(_logger, logging.INFO, "group tables built", log_ctx, fields={"groups": len(groups)})
    return tables
