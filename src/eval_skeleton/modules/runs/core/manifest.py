"""Manifest assembly for the runs module (Requirement 19).

Pure assembly plus one git lookup. Nothing here writes a file (see
`result_store`) and nothing reads the environment, so no secret can reach a
manifest.
"""

import subprocess
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

import numpy as np

from eval_skeleton.modules.generation import Response
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.runs.core.models import (
    RunConfig,
    RunManifest,
    RunStatus,
    UnitRecord,
)
from eval_skeleton.shared.logging import get_logger

_logger = get_logger("runs")

UNKNOWN_COMMIT = "unknown"
_GIT_TIMEOUT_S = 5.0


def get_git_commit() -> str:
    """Return the current git commit hash, or `unknown` with a warning (19.4)."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        _logger.warning("git commit could not be determined; recording %s", UNKNOWN_COMMIT)
        return UNKNOWN_COMMIT
    commit = proc.stdout.strip()
    if proc.returncode != 0 or not commit:
        _logger.warning("git commit could not be determined; recording %s", UNKNOWN_COMMIT)
        return UNKNOWN_COMMIT
    return commit


def latency_percentiles(
    responses: Iterable[Response],
    units: Iterable[UnitRecord],
) -> tuple[dict[str, float], dict[str, float]]:
    """Return latency p50 and p95 per candidate model id.

    Only non-error, non-cached Responses count (19.6): a cache hit measures disk
    speed and an error record measures a failure, neither is model latency.
    A model with no such Response gets no entry.
    """
    model_of = {unit.response_id: unit.candidate_model_id for unit in units}
    samples: dict[str, list[float]] = {}
    for response in responses:
        if response.error is not None or response.cache_hit:
            continue
        model_id = model_of.get(response.response_id)
        if model_id is None:
            continue
        samples.setdefault(model_id, []).append(response.latency_s)
    p50 = {m: float(np.percentile(v, 50)) for m, v in samples.items()}
    p95 = {m: float(np.percentile(v, 95)) for m, v in samples.items()}
    return p50, p95


def returned_model_ids(
    responses: Iterable[Response],
    units: Iterable[UnitRecord],
) -> dict[str, list[str]]:
    """Return every distinct model id the API returned, per candidate model (19.5).

    Ids are sorted so the manifest does not depend on completion order.
    """
    model_of = {unit.response_id: unit.candidate_model_id for unit in units}
    found: dict[str, set[str]] = {}
    for response in responses:
        model_id = model_of.get(response.response_id)
        if model_id is None or response.model_id_returned is None:
            continue
        found.setdefault(model_id, set()).add(response.model_id_returned)
    return {model_id: sorted(ids) for model_id, ids in found.items()}


def build_manifest(
    *,
    config: RunConfig,
    run_id: str,
    status: RunStatus,
    responses: list[Response],
    judgements: list[Judgement],
    units: list[UnitRecord],
    taskset_hash: str | None,
    rubric_hash: str | None,
    resolved_families: Mapping[str, str],
    cost_estimate_usd: float | None,
    total_cost_usd: float,
    calls_cost_reported: int = 0,
    calls_cost_price_list: int = 0,
    calls_cached: int = 0,
    calls_not_made: int = 0,
    created_at: datetime | None = None,
    git_commit: str | None = None,
) -> RunManifest:
    """Assemble the manifest of a run that was not refused (19.2, 19.3).

    Token totals cover calls actually made (generation and judge), so cache
    hits add none. Spend totals come from the caller's spend tracker.
    """
    if status is RunStatus.REFUSED:
        raise ValueError("status: use build_refused_manifest for a refused run")
    p50, p95 = latency_percentiles(responses, units)
    made_responses = [r for r in responses if not r.cache_hit]
    made_judgements = [j for j in judgements if not j.cache_hit]
    dry_run = config.dry_run_task_count is not None
    return RunManifest(
        run_id=run_id,
        created_at_utc=created_at or datetime.now(UTC),
        git_commit=git_commit if git_commit is not None else get_git_commit(),
        status=status,
        candidate_model_ids=list(config.candidate_model_ids),
        judge_model_id=config.judge_model_id,
        returned_model_ids=returned_model_ids(responses, units),
        resolved_families=dict(resolved_families),
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        judge_temperature=config.judge_temperature,
        judge_max_tokens=config.judge_max_tokens,
        reasoning_effort=config.reasoning_effort,
        judge_reasoning_effort=config.judge_reasoning_effort,
        max_concurrency=config.max_concurrency,
        k=config.k,
        taskset_hash=taskset_hash,
        rubric_hash=rubric_hash,
        cost_cap_usd=config.max_cost_usd,
        cost_estimate_usd=cost_estimate_usd,
        total_cost_usd=total_cost_usd,
        calls_cost_reported=calls_cost_reported,
        calls_cost_price_list=calls_cost_price_list,
        calls_cached=calls_cached,
        calls_not_made=calls_not_made,
        total_prompt_tokens=sum(r.prompt_tokens for r in made_responses)
        + sum(j.prompt_tokens for j in made_judgements),
        total_completion_tokens=sum(r.completion_tokens for r in made_responses)
        + sum(j.completion_tokens for j in made_judgements),
        latency_p50_by_model=p50,
        latency_p95_by_model=p95,
        dry_run=dry_run,
        dry_run_task_count=config.dry_run_task_count,
        error_response_count=sum(1 for r in responses if r.error is not None),
        error_judgement_count=sum(1 for j in judgements if j.error is not None),
    )


def build_refused_manifest(
    *,
    run_id: str,
    reason: str,
    cost_cap_usd: float,
    config: RunConfig | None = None,
    taskset_hash: str | None = None,
    rubric_hash: str | None = None,
    resolved_families: Mapping[str, str] | None = None,
    cost_estimate_usd: float | None = None,
    created_at: datetime | None = None,
    git_commit: str | None = None,
) -> RunManifest:
    """Assemble a Refused_Manifest (19.8, 19.9).

    Holds every field known at refusal time and zero tokens, zero cost, zero
    call counts and no latency. `config` may be None when the Run_Config was
    invalid, in which case only the run id, time, commit, reason and cap remain.
    """
    fields: dict[str, object] = {}
    if config is not None:
        fields = {
            "candidate_model_ids": list(config.candidate_model_ids),
            "judge_model_id": config.judge_model_id,
            "temperature": config.temperature,
            "max_tokens": config.max_tokens,
            "judge_temperature": config.judge_temperature,
            "judge_max_tokens": config.judge_max_tokens,
            "reasoning_effort": config.reasoning_effort,
            "judge_reasoning_effort": config.judge_reasoning_effort,
            "max_concurrency": config.max_concurrency,
            "k": config.k,
            "dry_run": config.dry_run_task_count is not None,
            "dry_run_task_count": config.dry_run_task_count,
        }
    return RunManifest(
        run_id=run_id,
        created_at_utc=created_at or datetime.now(UTC),
        git_commit=git_commit if git_commit is not None else get_git_commit(),
        status=RunStatus.REFUSED,
        reason=reason,
        resolved_families=dict(resolved_families or {}),
        taskset_hash=taskset_hash,
        rubric_hash=rubric_hash,
        cost_cap_usd=cost_cap_usd,
        cost_estimate_usd=cost_estimate_usd,
        total_cost_usd=0.0,
        total_prompt_tokens=0,
        total_completion_tokens=0,
        **fields,  # type: ignore[arg-type]
    )
