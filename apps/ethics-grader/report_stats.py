"""Cost, latency and label helpers for the ethics-grader report. Public module APIs only."""

# Findings from reading runs/core (task 1.1):
# - Percentiles: float(np.percentile(values, 50 or 95)) with numpy's default linear
#   interpolation, the same call the manifest uses for per-model latency.
# - model_latency and median_latency skip only responses with error is not None.
#   Cache hits are included: a cached Response keeps the latency_s of the original call,
#   so it is real model latency (the manifest skips them, and is wrong to).
#   A model with no usable response gets None.
# - stored_cost sums reported_cost_usd over ALL stored responses and judgements, None
#   counts as 0, and cache hits are NOT skipped. On a multi-pass run the earlier passes'
#   responses come back as cache hits in the last pass, and their stored cost is the real
#   cost of producing the run.
# - The manifest differs: it counts cache hits as 0 and prices None via token rates. So
#   stored_cost equals manifest.total_cost_usd only for a fresh single pass where every
#   call reports a cost.

import math
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from eval_skeleton.modules.runs import RunResult


@dataclass(frozen=True)
class LatencyStats:
    """p50 and p95 of latency_s in seconds."""

    p50: float
    p95: float


def stored_cost(result: RunResult) -> float:
    """Sum reported_cost_usd over every stored response and judgement; None counts as 0."""
    costs = [r.reported_cost_usd or 0.0 for r in result.responses]
    costs.extend(j.reported_cost_usd or 0.0 for j in result.judgements)
    return math.fsum(costs)


def _latencies_by_model(result: RunResult) -> dict[str, list[float]]:
    """Group latency_s of candidate responses without an error by model id; cache hits count."""
    model_of = {u.response_id: u.candidate_model_id for u in result.units}
    grouped: dict[str, list[float]] = defaultdict(list)
    for response in result.responses:
        model = model_of.get(response.response_id)
        if model is None or response.error is not None:
            continue
        grouped[model].append(response.latency_s)
    return grouped


def model_latency(result: RunResult) -> dict[str, LatencyStats | None]:
    """Return p50 and p95 per candidate model; None when the model has no stored response."""
    grouped = _latencies_by_model(result)
    stats: dict[str, LatencyStats | None] = {}
    for model in result.candidate_model_ids:
        values = grouped.get(model)
        if not values:
            stats[model] = None
            continue
        stats[model] = LatencyStats(
            p50=float(np.percentile(values, 50)),
            p95=float(np.percentile(values, 95)),
        )
    return stats


def median_latency(result: RunResult) -> float | None:
    """Return the p50 of latency_s over all stored candidate responses, or None when empty."""
    values = [v for vs in _latencies_by_model(result).values() for v in vs]
    if not values:
        return None
    return float(np.percentile(values, 50))


def run_name(taskset_name: str, run_id: str) -> str:
    """Return "<task set name> · run <first 8 chars of run id>"."""
    return f"{taskset_name} · run {run_id[:8]}"


def constitution_label(text: str) -> str:
    """Return the collapsed-block label holding the character count of the text."""
    return f"Constitution ({len(text)} characters)"


def format_kappa(kappa: float | None) -> str:
    """Return the kappa to two decimals, or "undefined" when kappa is None."""
    if kappa is None:
        return "undefined"
    return f"{kappa:.2f}"
