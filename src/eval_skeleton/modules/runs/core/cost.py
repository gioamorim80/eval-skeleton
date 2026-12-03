"""Cost estimation, per-call actual spend and the spend tracker for the cost cap.

The Cost_Estimate uses Price_List prices only and never a Reported_Cost
(Requirement 16.3). Actual_Spend prefers the Reported_Cost (16.4). The cap
limits paid calls only; cached calls cost nothing (16.7, 16.13).
"""

import asyncio
import math
from pathlib import Path
from typing import Literal

from eval_skeleton.modules.generation import (
    GenerationParams,
    ModelPrice,
    token_estimate,
)
from eval_skeleton.modules.generation import (
    is_cached as generation_is_cached,
)
from eval_skeleton.modules.judging import JudgeInput, judge_prompt_messages
from eval_skeleton.modules.judging import is_cached as judging_is_cached
from eval_skeleton.modules.runs.core.models import Condition, CostEstimate, RunConfig
from eval_skeleton.modules.tasksets import Rubric, Task, TaskSet

SpendSource = Literal["reported", "price_list", "cache"]


def _price_for(prices: dict[str, ModelPrice], model_id: str) -> ModelPrice:
    """Return the Price_List entry of `model_id`, or raise a ValueError naming the model."""
    price = prices.get(model_id)
    if price is None:
        raise ValueError(f"no price in the Price_List for model {model_id!r}")
    return price


def _condition_messages(
    condition: Condition, task: Task, system_text: str | None
) -> list[dict[str, str]]:
    """Build the messages of one generation call: optional system prompt, then the task prompt."""
    messages: list[dict[str, str]] = []
    if condition.system_prompt_path is not None and system_text is not None:
        messages.append({"role": "system", "content": system_text})
    messages.append({"role": "user", "content": task.prompt})
    return messages


def estimate_cost(
    config: RunConfig,
    taskset: TaskSet,
    rubric: Rubric,
    prices: dict[str, ModelPrice],
    cache_dir: Path,
) -> CostEstimate:
    """Return an upper-bound Cost_Estimate for every call not served from cache.

    `cache_dir` is the directory holding the generation cache; the judgement
    cache is read from `cache_dir` too, so the caller passes the directory it
    gave to `generate` and `judge`. Generation calls charge the prompt
    Token_Estimate and a `max_tokens` allowance. Judge calls charge the empty-
    response judge prompt plus `max_tokens` (the unknown response) as prompt
    tokens and `judge_max_tokens` as the allowance (16.2, 16.12). A judge call
    is skipped only when its Response and its Judgement are both cached (16.13).
    """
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
    judge_price = _price_for(prices, config.judge_model_id)
    system_texts = {
        c.name: Path(c.system_prompt_path).read_text(encoding="utf-8")
        for c in config.conditions
        if c.system_prompt_path is not None
    }

    by_model: dict[str, float] = {}
    calls_not_cached = 0

    for task in taskset.tasks:
        empty_judge_prompt = token_estimate(judge_prompt_messages(task.prompt, "", rubric))
        judge_prompt_tokens = empty_judge_prompt + config.max_tokens
        judge_cost = (
            judge_prompt_tokens * judge_price.prompt_usd_per_token
            + config.judge_max_tokens * judge_price.completion_usd_per_token
        )
        for candidate_id in config.candidate_model_ids:
            price = _price_for(prices, candidate_id)
            for condition in config.conditions:
                messages = _condition_messages(condition, task, system_texts.get(condition.name))
                gen_cost = (
                    token_estimate(messages) * price.prompt_usd_per_token
                    + config.max_tokens * price.completion_usd_per_token
                )
                for sample_index in range(config.k):
                    cached = generation_is_cached(
                        candidate_model_id=candidate_id,
                        condition_messages=messages,
                        params=gen_params,
                        sample_index=sample_index,
                        task=task,
                        condition_name=condition.name,
                        cache_dir=cache_dir,
                    )
                    if cached is None:
                        by_model[candidate_id] = by_model.get(candidate_id, 0.0) + gen_cost
                        by_model[config.judge_model_id] = (
                            by_model.get(config.judge_model_id, 0.0) + judge_cost
                        )
                        calls_not_cached += 2
                        continue
                    judge_input = JudgeInput(
                        task_prompt=task.prompt,
                        response_text=cached.text,
                        response_id=cached.response_id,
                        response_is_error=cached.error is not None,
                    )
                    # An error Response needs no judge call (judge() returns without calling).
                    if judge_input.response_is_error or judging_is_cached(
                        judge_input=judge_input,
                        rubric=rubric,
                        judge_model_id=config.judge_model_id,
                        judge_params=judge_params,
                        cache_dir=cache_dir,
                    ):
                        continue
                    by_model[config.judge_model_id] = (
                        by_model.get(config.judge_model_id, 0.0) + judge_cost
                    )
                    calls_not_cached += 1

    return CostEstimate(
        total_usd=sum(by_model.values()),
        by_model=by_model,
        calls_not_cached=calls_not_cached,
    )


def actual_spend(
    prompt_tokens: int,
    completion_tokens: int,
    reported_cost_usd: float | None,
    cache_hit: bool,
    price: ModelPrice,
) -> tuple[float, SpendSource]:
    """Return `(usd, source)` for one call.

    A cache hit costs 0.0 (source "cache"). Otherwise the Reported_Cost wins
    (source "reported"), and without one the Price_List rate times the actual
    token counts is used (source "price_list").
    """
    if cache_hit:
        return 0.0, "cache"
    if reported_cost_usd is not None:
        return reported_cost_usd, "reported"
    usd = (
        prompt_tokens * price.prompt_usd_per_token
        + completion_tokens * price.completion_usd_per_token
    )
    return usd, "price_list"


class SpendTracker:
    """Accumulates Actual_Spend across concurrent calls and enforces the Cost_Cap.

    All mutations happen under one `asyncio.Lock`. Only paid calls are checked
    against the cap, so cached calls are served even after the cap is reached.
    """

    def __init__(self, cost_cap_usd: float) -> None:
        """Create a tracker with zero spend for the given Cost_Cap."""
        self.cost_cap_usd = cost_cap_usd
        self.total_usd = 0.0
        self.calls_cost_reported = 0
        self.calls_cost_price_list = 0
        self.calls_cached = 0
        self.calls_not_made = 0
        self._lock = asyncio.Lock()

    async def admit_paid_call(self) -> bool:
        """Return True if a paid call may start; otherwise count it in `calls_not_made`.

        The call is refused when accumulated spend has reached the Cost_Cap.
        """
        async with self._lock:
            if self.total_usd >= self.cost_cap_usd:
                self.calls_not_made += 1
                return False
            return True

    async def record_not_made(self) -> None:
        """Count a paid call that was not made, such as a judge call with no Response."""
        async with self._lock:
            self.calls_not_made += 1

    async def record_cached(self) -> None:
        """Count a call served from cache at zero spend."""
        async with self._lock:
            self.calls_cached += 1

    async def record_call(
        self,
        prompt_tokens: int,
        completion_tokens: int,
        reported_cost_usd: float | None,
        cache_hit: bool,
        price: ModelPrice,
    ) -> float:
        """Add the Actual_Spend of one finished call, bump its counter and return the USD."""
        usd, source = actual_spend(
            prompt_tokens, completion_tokens, reported_cost_usd, cache_hit, price
        )
        if not math.isfinite(usd):
            usd = 0.0
        async with self._lock:
            self.total_usd += usd
            if source == "reported":
                self.calls_cost_reported += 1
            elif source == "price_list":
                self.calls_cost_price_list += 1
            else:
                self.calls_cached += 1
        return usd
