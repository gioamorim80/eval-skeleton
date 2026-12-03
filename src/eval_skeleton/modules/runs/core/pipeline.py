"""`execute_run`: generate, judge and store one run (Requirement 18).

The function takes no Scoring_Function and computes no Rate. It stores the
Responses, Judgements and Group_Tables; an app computes rates later from the
saved run.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path

from eval_skeleton.modules.generation import (
    GenerationParams,
    ModelPrice,
    ModelProvider,
    Response,
    compute_response_id,
    generate,
)
from eval_skeleton.modules.generation import is_cached as generation_is_cached
from eval_skeleton.modules.judging import JudgeInput, Judgement, judge
from eval_skeleton.modules.judging import is_cached as judging_is_cached
from eval_skeleton.modules.runs.core.concurrency import CallLimiter
from eval_skeleton.modules.runs.core.cost import SpendTracker, _condition_messages
from eval_skeleton.modules.runs.core.grouping import build_group_tables
from eval_skeleton.modules.runs.core.groups import split_groups
from eval_skeleton.modules.runs.core.manifest import build_manifest, build_refused_manifest
from eval_skeleton.modules.runs.core.models import (
    Condition,
    RunConfig,
    RunRefusedError,
    RunResult,
    RunStatus,
    UnitRecord,
)
from eval_skeleton.modules.runs.core.preflight import DEFAULT_CACHE_DIR, PreflightResult, preflight
from eval_skeleton.modules.runs.core.provider_factory import build_provider
from eval_skeleton.modules.runs.core.result_store import write_refused, write_result
from eval_skeleton.modules.tasksets import Rubric, Task
from eval_skeleton.shared.logging import LogContext, get_logger, log

_logger = get_logger("runs")


@dataclass(frozen=True)
class _Unit:
    """One (task, candidate, condition, sample) call pair with its fixed result slot."""

    slot: int
    task: Task
    candidate_model_id: str
    condition: Condition
    sample_index: int
    response_id: str
    messages: list[dict[str, str]]


def _build_units(
    config: RunConfig, pre: PreflightResult, system_texts: dict[str, str]
) -> list[_Unit]:
    """List every unit in the fixed order of task, candidate, condition, sample (18.12)."""
    assert pre.taskset is not None
    units: list[_Unit] = []
    for task in pre.taskset.tasks:
        for candidate_id in config.candidate_model_ids:
            for condition in config.conditions:
                messages = _condition_messages(condition, task, system_texts.get(condition.name))
                for sample_index in range(config.k):
                    units.append(
                        _Unit(
                            slot=len(units),
                            task=task,
                            candidate_model_id=candidate_id,
                            condition=condition,
                            sample_index=sample_index,
                            response_id=compute_response_id(
                                task.id, candidate_id, condition.name, sample_index
                            ),
                            messages=messages,
                        )
                    )
    return units


def _emit_mapping_lines(units: list[_Unit], ctx: LogContext) -> None:
    """Log one Mapping_Line per Response_ID, before any call is dispatched (22.14)."""
    for unit in units:
        log(
            _logger,
            logging.INFO,
            f"mapping response {unit.response_id}: task {unit.task.id}, "
            f"candidate {unit.candidate_model_id}, condition {unit.condition.name}, "
            f"sample {unit.sample_index}",
            ctx.for_call(response_id=unit.response_id),
            fields={
                "task_id": unit.task.id,
                "candidate_model_id": unit.candidate_model_id,
                "condition": unit.condition.name,
                "sample_index": unit.sample_index,
            },
        )


def _refuse(
    config: RunConfig,
    pre: PreflightResult,
    run_id: str,
    ctx: LogContext,
) -> RunRefusedError:
    """Write the Refused_Manifest, then return the error for the caller to raise (19.10, 19.13)."""
    reason = pre.reason or "refused"
    log(_logger, logging.WARNING, f"run refused: {reason}", ctx)
    try:
        manifest = build_refused_manifest(
            run_id=run_id,
            reason=reason,
            cost_cap_usd=config.max_cost_usd,
            config=config,
            taskset_hash=pre.taskset_hash,
            rubric_hash=pre.rubric_hash,
            resolved_families=pre.resolved_families,
            cost_estimate_usd=pre.estimate.total_usd if pre.estimate is not None else None,
        )
        path = write_refused(manifest, config.output_dir)
        log(_logger, logging.INFO, f"refused manifest written to {path}", ctx)
    except (OSError, ValueError) as exc:
        # The refusal itself must still reach the caller, so a failed write is only logged.
        log(
            _logger,
            logging.ERROR,
            f"refused manifest could not be written ({type(exc).__name__})",
            ctx,
        )
    return RunRefusedError(reason, run_id)


async def _run_unit(
    unit: _Unit,
    *,
    provider: ModelProvider,
    limiter: CallLimiter,
    rubric: Rubric,
    prices: dict[str, ModelPrice],
    config: RunConfig,
    gen_params: GenerationParams,
    judge_params: GenerationParams,
    cache_dir: Path,
    ctx: LogContext,
    responses: list[Response | None],
    judgements: list[Judgement | None],
) -> None:
    """Generate and judge one unit, writing into its slots; a call not made leaves a None."""
    call_ctx = ctx.for_call(response_id=unit.response_id)

    # Classify before consulting the tracker: cached calls are never capped (16.13).
    gen_cached = (
        generation_is_cached(
            candidate_model_id=unit.candidate_model_id,
            condition_messages=unit.messages,
            params=gen_params,
            sample_index=unit.sample_index,
            task=unit.task,
            condition_name=unit.condition.name,
            cache_dir=cache_dir,
            log_ctx=call_ctx,
        )
        is not None
    )
    response = await limiter.run(
        lambda: generate(
            provider,
            task=unit.task,
            candidate_model_id=unit.candidate_model_id,
            condition_name=unit.condition.name,
            condition_messages=unit.messages,
            params=gen_params,
            sample_index=unit.sample_index,
            cache_dir=cache_dir,
            log_ctx=call_ctx,
        ),
        cached=gen_cached,
        price=prices[unit.candidate_model_id],
    )
    if response is None:
        # The generation was a paid call not made, so its judge call is not made either.
        await limiter.record_not_made()
        return
    responses[unit.slot] = response

    # Only the task prompt, response text and opaque id reach the judge (18.7).
    judge_input = JudgeInput(
        task_prompt=unit.task.prompt,
        response_text=response.text,
        response_id=response.response_id,
        response_is_error=response.error is not None,
    )
    if judge_input.response_is_error:
        # judge() returns an error Judgement without a call, so there is nothing to cap or count.
        judgements[unit.slot] = await judge(
            provider,
            judge_input=judge_input,
            rubric=rubric,
            judge_model_id=config.judge_model_id,
            judge_params=judge_params,
            cache_dir=cache_dir,
            log_ctx=call_ctx,
        )
        return
    judge_cached = judging_is_cached(
        judge_input=judge_input,
        rubric=rubric,
        judge_model_id=config.judge_model_id,
        judge_params=judge_params,
        cache_dir=cache_dir,
        log_ctx=call_ctx,
    )
    judgements[unit.slot] = await limiter.run(
        lambda: judge(
            provider,
            judge_input=judge_input,
            rubric=rubric,
            judge_model_id=config.judge_model_id,
            judge_params=judge_params,
            cache_dir=cache_dir,
            log_ctx=call_ctx,
        ),
        cached=judge_cached,
        price=prices[config.judge_model_id],
    )


async def _execute(
    config: RunConfig,
    provider: ModelProvider | None,
    cache_dir: Path,
    run_id: str,
    ctx: LogContext,
) -> RunResult:
    """Run preflight, the calls and the bookkeeping of one run."""
    if provider is None:
        provider = build_provider(config)
    pre = await preflight(config, provider, cache_dir=cache_dir)
    if pre.refused:
        raise _refuse(config, pre, run_id, ctx)
    assert pre.taskset is not None
    assert pre.rubric is not None
    rubric = pre.rubric

    system_texts = {
        c.name: Path(c.system_prompt_path).read_text(encoding="utf-8")
        for c in config.conditions
        if c.system_prompt_path is not None
    }
    units = _build_units(config, pre, system_texts)
    _emit_mapping_lines(units, ctx)

    gen_params = GenerationParams(
        temperature=config.temperature,
        max_tokens=config.max_tokens,
        reasoning_effort=config.reasoning_effort,
    )
    judge_params = GenerationParams(
        temperature=config.judge_temperature,
        max_tokens=config.judge_max_tokens,
        reasoning_effort=config.judge_reasoning_effort,
    )
    tracker = SpendTracker(config.max_cost_usd)
    limiter = CallLimiter(config.max_concurrency, tracker)
    responses: list[Response | None] = [None] * len(units)
    judgements: list[Judgement | None] = [None] * len(units)
    await asyncio.gather(
        *(
            _run_unit(
                unit,
                provider=provider,
                limiter=limiter,
                rubric=rubric,
                prices=pre.prices,
                config=config,
                gen_params=gen_params,
                judge_params=judge_params,
                cache_dir=cache_dir,
                ctx=ctx,
                responses=responses,
                judgements=judgements,
            )
            for unit in units
        )
    )

    # Slots of calls that were never made are dropped; the rest keep their relative order.
    kept_units = [
        UnitRecord(
            response_id=u.response_id,
            task_id=u.task.id,
            candidate_model_id=u.candidate_model_id,
            condition_name=u.condition.name,
            sample_index=u.sample_index,
        )
        for u in units
        if responses[u.slot] is not None
    ]
    kept_responses = [r for r in responses if r is not None]
    kept_judgements = [j for j in judgements if j is not None]

    status = RunStatus.STOPPED_COST_CAP if tracker.calls_not_made >= 1 else RunStatus.COMPLETED
    manifest = build_manifest(
        config=config,
        run_id=run_id,
        status=status,
        responses=kept_responses,
        judgements=kept_judgements,
        units=kept_units,
        taskset_hash=pre.taskset_hash,
        rubric_hash=pre.rubric_hash,
        resolved_families=pre.resolved_families,
        cost_estimate_usd=pre.estimate.total_usd if pre.estimate is not None else None,
        total_cost_usd=tracker.total_usd,
        calls_cost_reported=tracker.calls_cost_reported,
        calls_cost_price_list=tracker.calls_cost_price_list,
        calls_cached=tracker.calls_cached,
        calls_not_made=tracker.calls_not_made,
    )
    result = RunResult(
        manifest=manifest,
        responses=kept_responses,
        judgements=kept_judgements,
        tasks=list(pre.taskset.tasks),
        candidate_model_ids=list(config.candidate_model_ids),
        condition_names=[c.name for c in config.conditions],
        units=kept_units,
    )
    # split_groups first, then one analysis call per Group; no Rate enters the tables (18.15).
    tables = build_group_tables(split_groups(result), rubric, log_ctx=ctx)
    result = result.model_copy(update={"group_tables": tables})

    path = write_result(result, config.output_dir)
    log(
        _logger,
        logging.INFO,
        f"run {status.value}: result written to {path}",
        ctx,
        fields={"calls_not_made": tracker.calls_not_made},
    )
    return result


def execute_run(
    config: RunConfig,
    *,
    provider: ModelProvider | None = None,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> RunResult:
    """Run one evaluation: generate k samples, judge each, store the result and return it.

    Assigns the run id and builds the `LogContext` before anything else, so every
    record of a completed, stopped or refused run carries the id (22.8). Raises
    `RunRefusedError` after the Refused_Manifest is written (or the write failed
    and was logged). Takes no Scoring_Function and computes no Rate.

    Args:
        config: The validated Run_Config.
        provider: Injection point for tests; built from `config.provider` when None.
        cache_dir: Root of the `generation/` and `judging/` caches.
    """
    run_id = uuid.uuid4().hex
    ctx = LogContext.for_run(run_id)
    return asyncio.run(_execute(config, provider, Path(cache_dir), run_id, ctx))
