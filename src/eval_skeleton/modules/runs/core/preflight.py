"""Pre-flight refusal checks shared by `estimate_run` and `execute_run`.

The checks run in one fixed order and stop at the first that applies, so the
two entry points can never disagree about whether a run is refused. Nothing
here makes a completion call, writes a file or creates a `LogContext`.
"""

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from eval_skeleton.modules.generation import ModelPrice, ModelProvider
from eval_skeleton.modules.runs.core.cost import estimate_cost
from eval_skeleton.modules.runs.core.family import resolve_family
from eval_skeleton.modules.runs.core.models import CostEstimate, RunConfig
from eval_skeleton.modules.runs.core.provider_factory import build_provider
from eval_skeleton.modules.tasksets import (
    Rubric,
    RubricValidationError,
    TaskSet,
    TasksetValidationError,
    load_rubric,
    load_taskset,
    rubric_hash,
    taskset_hash,
)

# Root of the generation and judging caches (`.cache/generation`, `.cache/judging`).
DEFAULT_CACHE_DIR = Path(".cache")


class EstimateOutcome(BaseModel):
    """Result of an Estimate_Only_Check.

    Either `would_be_refused` is False and `by_model` holds the per-model
    breakdown, or it is True and `reason` is the Refusal_Reason a real run
    would record. `estimate` is also filled in for an over-cap outcome so the
    caller can print it; it is None for refusals found before the estimate.
    """

    model_config = ConfigDict(extra="forbid")

    cap_usd: float
    would_be_refused: bool
    reason: str | None = None
    estimate: CostEstimate | None = None
    by_model: dict[str, float] = Field(default_factory=dict)


class PreflightResult(BaseModel):
    """Outcome of `preflight`: a refusal reason, or the data a run needs to continue.

    `taskset` is already limited to the first N tasks on a dry run. The hashes
    are those of the files as loaded, before any dry-run limit.
    """

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    config: RunConfig
    reason: str | None = None
    estimate: CostEstimate | None = None
    taskset: TaskSet | None = None
    rubric: Rubric | None = None
    taskset_hash: str | None = None
    rubric_hash: str | None = None
    prices: dict[str, ModelPrice] = Field(default_factory=dict)
    resolved_families: dict[str, str] = Field(default_factory=dict)

    @property
    def refused(self) -> bool:
        """Return True when a refusal condition applied."""
        return self.reason is not None


def _refuse(result: PreflightResult, reason: str) -> PreflightResult:
    """Return `result` with the Refusal_Reason set."""
    result.reason = reason
    return result


def _format_breakdown(by_model: Mapping[str, float]) -> str:
    """Render the per-model estimate as `model: $x` pairs for a Refusal_Reason."""
    return ", ".join(f"{model}: ${usd:.6f}" for model, usd in sorted(by_model.items()))


async def preflight(
    config: RunConfig | Mapping[str, Any],
    provider: ModelProvider | None = None,
    *,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> PreflightResult:
    """Evaluate the refusal conditions in their fixed order and return the result.

    A mapping is validated first (check 1); an invalid one raises the pydantic
    validation error naming the field, because no run can be formed from it.
    The remaining checks fill `reason` instead of raising. On a dry run the
    Task_Set is limited to its first N tasks before the estimate is computed.
    """
    if not isinstance(config, RunConfig):
        config = RunConfig.model_validate(config)
    result = PreflightResult(config=config)

    # 2. Task set and rubric files.
    taskset_file = Path(config.taskset_path)
    rubric_file = Path(config.rubric_path)
    if not taskset_file.is_file():
        return _refuse(result, f"task set file not found: {config.taskset_path}")
    if not rubric_file.is_file():
        return _refuse(result, f"rubric file not found: {config.rubric_path}")
    try:
        taskset = load_taskset(taskset_file)
    except TasksetValidationError as exc:
        return _refuse(result, f"task set file {config.taskset_path} is invalid: {exc}")
    try:
        rubric = load_rubric(rubric_file)
    except RubricValidationError as exc:
        return _refuse(result, f"rubric file {config.rubric_path} is invalid: {exc}")
    result.taskset_hash = taskset_hash(taskset)
    result.rubric_hash = rubric_hash(rubric)

    # 3. System prompt files.
    for condition in config.conditions:
        path = condition.system_prompt_path
        if path is None:
            continue
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError:
            return _refuse(
                result,
                f"system prompt file for condition {condition.name!r} not found: {path}",
            )
        if not text.strip():
            return _refuse(
                result,
                f"system prompt file for condition {condition.name!r} is empty: {path}",
            )

    # 4. Every model needs a resolved family.
    resolved: dict[str, str] = {}
    for model_id in (config.judge_model_id, *config.candidate_model_ids):
        family = resolve_family(model_id, config.family_overrides)
        if family is None:
            return _refuse(
                result,
                f"model {model_id!r} has no resolvable family; "
                "a Family_Override is required for it",
            )
        resolved[model_id] = family
    result.resolved_families = resolved

    # 5. Judge independence.
    judge_family = resolved[config.judge_model_id]
    conflicting = [c for c in config.candidate_model_ids if resolved[c] == judge_family]
    if conflicting:
        return _refuse(
            result,
            f"judge model {config.judge_model_id!r} shares family {judge_family!r} "
            f"with candidate model(s): {', '.join(repr(c) for c in conflicting)}",
        )

    # 6. Prices for the judge and every candidate. Checked before the cap because
    # the estimate cannot be computed without them.
    if provider is None:
        provider = build_provider(config)
    prices = await provider.price_list()
    for model_id in (config.judge_model_id, *config.candidate_model_ids):
        if model_id not in prices:
            return _refuse(result, f"no price in the Price_List for model {model_id!r}")
    result.prices = prices

    # 7. Cost cap. A dry run estimates only its first N tasks (17.2).
    if config.dry_run_task_count is not None:
        taskset = taskset.model_copy(update={"tasks": taskset.tasks[: config.dry_run_task_count]})
    result.taskset = taskset
    result.rubric = rubric
    estimate = estimate_cost(config, taskset, rubric, prices, cache_dir)
    result.estimate = estimate
    if estimate.total_usd > config.max_cost_usd:
        return _refuse(
            result,
            f"cost estimate ${estimate.total_usd:.6f} exceeds the cost cap "
            f"${config.max_cost_usd:.6f}; per model: {_format_breakdown(estimate.by_model)}",
        )
    return result


def estimate_run(
    config: RunConfig,
    *,
    provider: ModelProvider | None = None,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> EstimateOutcome:
    """Run every refusal check and compute the Cost_Estimate without side effects.

    Makes no completion call, writes no file and creates no `LogContext`.
    Raises the pydantic validation error for a structurally invalid config
    given as a mapping.
    """
    result = asyncio.run(preflight(config, provider, cache_dir=cache_dir))
    estimate = result.estimate
    return EstimateOutcome(
        cap_usd=result.config.max_cost_usd,
        would_be_refused=result.refused,
        reason=result.reason,
        estimate=estimate,
        by_model=dict(estimate.by_model) if estimate is not None and not result.refused else {},
    )
