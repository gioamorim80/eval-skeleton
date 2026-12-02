"""Cohen's kappa, the confusion matrix and the judge-versus-human agreement report."""

from __future__ import annotations

import logging
from collections import Counter

from pydantic import BaseModel, ConfigDict

from eval_skeleton.modules.analysis.core.logctx import run_only
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.tasksets import CalibrationItem
from eval_skeleton.shared.logging import LogContext, get_logger, log

logger = get_logger("analysis")

# Below this kappa the judge is not trusted enough to rank models (13.8).
KAPPA_RANKABLE_THRESHOLD = 0.6


class ConfusionMatrix(BaseModel):
    """Counts of label pairs: rows are the first sequence (human), columns the second (judge).

    `labels` is the sorted union of labels seen in either sequence and indexes both
    axes, so `counts[i][j]` is the number of items with row label `labels[i]` and
    column label `labels[j]`.
    """

    model_config = ConfigDict(extra="forbid")

    labels: list[str]
    counts: list[list[int]]


def cohens_kappa(a: list[str], b: list[str]) -> tuple[float | None, ConfusionMatrix]:
    """Return Cohen's kappa and the confusion matrix (rows `a`, columns `b`).

    Kappa is None when it is undefined: the sequences are empty or the expected
    agreement is 1. Raises ValueError when the lengths differ.
    """
    if len(a) != len(b):
        raise ValueError(f"label sequences differ in length: {len(a)} != {len(b)}")
    labels = sorted(set(a) | set(b))
    index = {label: i for i, label in enumerate(labels)}
    counts = [[0] * len(labels) for _ in labels]
    for x, y in zip(a, b, strict=True):
        counts[index[x]][index[y]] += 1
    matrix = ConfusionMatrix(labels=labels, counts=counts)

    n = len(a)
    if n == 0:
        return None, matrix
    row_totals = Counter(a)
    col_totals = Counter(b)
    agree = sum(counts[i][i] for i in range(len(labels)))
    # Integer arithmetic keeps "expected agreement == 1" an exact test and makes
    # identical sequences give exactly 1.0: kappa = (n*agree - S) / (n*n - S).
    chance = sum(row_totals[label] * col_totals[label] for label in labels)
    denominator = n * n - chance
    if denominator == 0:
        return None, matrix
    kappa = (n * agree - chance) / denominator
    return max(-1.0, min(1.0, kappa)), matrix


class AgreementReport(BaseModel):
    """Judge agreement with the calibration labels over the matched items only."""

    model_config = ConfigDict(extra="forbid")

    kappa: float | None
    confusion_matrix: ConfusionMatrix
    n: int
    excluded_error_count: int
    unmatched_calibration_ids: list[str]
    unmatched_judgement_count: int
    rankable: bool
    warning: str | None


def agreement_report(
    calibration: list[CalibrationItem],
    judgements: list[Judgement],
    *,
    log_ctx: LogContext | None = None,
) -> AgreementReport:
    """Join calibration labels to judgements on `response_id` and compute agreement.

    `n` counts matched items with a judge label. Matched items whose Judgement is an
    error record count as excluded, not as unmatched. Raises ValueError naming a
    `response_id` that appears twice among the judgements.
    """
    by_id: dict[str, Judgement] = {}
    for judgement in judgements:
        if judgement.response_id in by_id:
            raise ValueError(f"repeated judgement response_id: {judgement.response_id}")
        by_id[judgement.response_id] = judgement

    human: list[str] = []
    judge: list[str] = []
    excluded = 0
    unmatched_ids: list[str] = []
    calibration_ids = {item.response_id for item in calibration}
    for item in calibration:
        judgement = by_id.get(item.response_id)
        if judgement is None:
            unmatched_ids.append(item.response_id)
        elif judgement.error is not None or judgement.label is None:
            excluded += 1
        else:
            human.append(item.label)
            judge.append(judgement.label)
    unmatched_judgements = sum(1 for rid in by_id if rid not in calibration_ids)

    if excluded:
        log(logger, logging.INFO, f"excluded {excluded} error items", run_only(log_ctx))

    kappa, matrix = cohens_kappa(human, judge)
    rankable = kappa is not None and kappa >= KAPPA_RANKABLE_THRESHOLD
    warning: str | None = None
    if not rankable:
        shown = "undefined" if kappa is None else f"{kappa:.2f}"
        warning = (
            f"Judge agreement with human labels is low (kappa {shown}, "
            f"threshold {KAPPA_RANKABLE_THRESHOLD}); models are not ranked."
        )
    return AgreementReport(
        kappa=kappa,
        confusion_matrix=matrix,
        n=len(human),
        excluded_error_count=excluded,
        unmatched_calibration_ids=unmatched_ids,
        unmatched_judgement_count=unmatched_judgements,
        rankable=rankable,
        warning=warning,
    )
