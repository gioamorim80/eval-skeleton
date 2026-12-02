"""`judge` and `is_cached`: judge calls behind the on-disk judgement cache."""

import logging
from pathlib import Path

from eval_skeleton.modules.generation import GenerationParams, ModelProvider
from eval_skeleton.modules.judging.core.cache import (
    cache_key,
    cache_path,
    read_cached,
    write_cached,
)
from eval_skeleton.modules.judging.core.models import JudgeInput, Judgement
from eval_skeleton.modules.judging.core.parsing import error_judgement, parse_judge_output
from eval_skeleton.modules.judging.core.prompt import judge_prompt_messages
from eval_skeleton.modules.tasksets import Rubric, rubric_hash
from eval_skeleton.shared.logging import LogContext, get_logger, log

_logger = get_logger("judging")

# The judge call does not depend on a candidate's sample index, so it is a constant.
_JUDGE_PROVIDER_INDEX = 0
_DEFAULT_TEMPERATURE = 0.0
_DEFAULT_MAX_TOKENS = 256


def _params(judge_params: GenerationParams | None) -> GenerationParams:
    """Return the caller's judge parameters, or temperature 0 and 256 tokens when none."""
    if judge_params is not None:
        return judge_params
    return GenerationParams(temperature=_DEFAULT_TEMPERATURE, max_tokens=_DEFAULT_MAX_TOKENS)


def _lookup(
    *,
    judge_input: JudgeInput,
    rubric: Rubric,
    judge_model_id: str,
    params: GenerationParams,
    cache_dir: Path,
    log_ctx: LogContext | None,
) -> tuple[list[dict[str, str]], Path, Judgement | None]:
    """Return the prompt, the cache path and the cached Judgement rebound to this call (or None)."""
    messages = judge_prompt_messages(judge_input.task_prompt, judge_input.response_text, rubric)
    key = cache_key(judge_model_id, messages, params, rubric_hash(rubric))
    path = cache_path(cache_dir, key)
    cached = read_cached(path, log_ctx)
    if cached is None:
        return messages, path, None
    # The key holds no Response_ID, so the entry may belong to another response.
    hit = cached.model_copy(update={"response_id": judge_input.response_id, "cache_hit": True})
    return messages, path, hit


def is_cached(
    *,
    judge_input: JudgeInput,
    rubric: Rubric,
    judge_model_id: str,
    judge_params: GenerationParams | None = None,
    cache_dir: Path,
    log_ctx: LogContext | None = None,
) -> bool:
    """Return True if `judge` with these inputs would be served from the cache.

    Builds the same key as `judge` and never calls a provider.
    """
    _, _, hit = _lookup(
        judge_input=judge_input,
        rubric=rubric,
        judge_model_id=judge_model_id,
        params=_params(judge_params),
        cache_dir=cache_dir,
        log_ctx=log_ctx,
    )
    return hit is not None


async def judge(
    provider: ModelProvider,
    *,
    judge_input: JudgeInput,
    rubric: Rubric,
    judge_model_id: str,
    judge_params: GenerationParams | None = None,
    cache_dir: Path,
    log_ctx: LogContext | None = None,
) -> Judgement:
    """Return one Judgement, from the cache when possible, else from `provider`.

    Never raises for a failed call or an unparseable reply: both come back as an
    error Judgement. Error Judgements are never cached. The returned
    `response_id` is always `judge_input.response_id`.
    """
    response_id = judge_input.response_id
    if judge_input.response_is_error:
        log(_logger, logging.INFO, "response is an error record, judge call skipped", log_ctx)
        return error_judgement(
            response_id, "response_error", "the response under review is an error record"
        )
    params = _params(judge_params)
    messages, path, hit = _lookup(
        judge_input=judge_input,
        rubric=rubric,
        judge_model_id=judge_model_id,
        params=params,
        cache_dir=cache_dir,
        log_ctx=log_ctx,
    )
    if hit is not None:
        log(_logger, logging.INFO, "judgement cache hit", log_ctx)
        return hit
    reply = await provider.complete(
        judge_model_id, messages, params, _JUDGE_PROVIDER_INDEX, log_ctx
    )
    spend = {
        "latency_s": reply.latency_s,
        "prompt_tokens": reply.prompt_tokens,
        "completion_tokens": reply.completion_tokens,
        "reported_cost_usd": reply.reported_cost_usd,
    }
    if reply.error is not None:
        log(_logger, logging.WARNING, f"judge call failed ({reply.error.kind})", log_ctx)
        return error_judgement(
            response_id, reply.error.kind, reply.error.message, **spend
        ).model_copy(update={"cache_hit": False})
    judgement = parse_judge_output(reply.text, rubric, response_id, log_ctx=log_ctx, **spend)
    if judgement.error is not None:
        return judgement
    try:
        write_cached(path, judgement)
    except OSError as exc:
        log(_logger, logging.WARNING, f"cache write failed ({type(exc).__name__})", log_ctx)
    log(_logger, logging.INFO, "judgement cache miss, judgement stored", log_ctx)
    return judgement
