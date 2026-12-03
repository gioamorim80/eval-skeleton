"""Cost, token and latency totals summed from a saved run's stored records."""

from dataclasses import dataclass

import numpy as np

from eval_skeleton.modules.runs import RunResult


@dataclass(frozen=True)
class StoredTotals:
    """Totals over every stored response and judgement of a saved run."""

    total_cost_usd: float
    responses_missing_cost: int
    judgements_missing_cost: int
    total_prompt_tokens: int
    total_completion_tokens: int
    latency_p50_by_model: dict[str, float]
    latency_p95_by_model: dict[str, float]


def stored_totals(result: RunResult) -> StoredTotals:
    """Sum cost and tokens over stored responses and judgements.

    The manifest totals are never read: they count only the last pass, while
    the stored records cover every pass. A record with no reported cost is
    skipped and counted, not treated as zero.
    """
    total_cost = 0.0
    missing = {"responses": 0, "judgements": 0}
    prompt_tokens = 0
    completion_tokens = 0

    for kind, records in (
        ("responses", result.responses),
        ("judgements", result.judgements),
    ):
        for record in records:
            prompt_tokens += record.prompt_tokens
            completion_tokens += record.completion_tokens
            if record.reported_cost_usd is None:
                missing[kind] += 1
            else:
                total_cost += record.reported_cost_usd

    model_by_response = {u.response_id: u.candidate_model_id for u in result.units}
    latencies: dict[str, list[float]] = {}
    for response in result.responses:
        model = model_by_response.get(response.response_id)
        # An error record's latency is a failure time, not model latency. A cache hit keeps
        # the original call's latency_s, so it counts. A model left with no usable response
        # has no entry, and callers read it as None.
        if model is not None and response.error is None:
            latencies.setdefault(model, []).append(response.latency_s)

    return StoredTotals(
        total_cost_usd=total_cost,
        responses_missing_cost=missing["responses"],
        judgements_missing_cost=missing["judgements"],
        total_prompt_tokens=prompt_tokens,
        total_completion_tokens=completion_tokens,
        latency_p50_by_model={m: float(np.percentile(v, 50)) for m, v in latencies.items()},
        latency_p95_by_model={m: float(np.percentile(v, 95)) for m, v in latencies.items()},
    )
