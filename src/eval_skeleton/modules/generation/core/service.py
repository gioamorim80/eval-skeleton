"""`generate` and `is_cached`: provider calls behind the on-disk response cache."""

import logging
from pathlib import Path

from eval_skeleton.modules.generation.core.cache import (
    cache_key,
    cache_path,
    read_cached,
    write_cached,
)
from eval_skeleton.modules.generation.core.models import GenerationParams, Response
from eval_skeleton.modules.generation.core.provider import ModelProvider
from eval_skeleton.modules.generation.core.response_id import compute_response_id
from eval_skeleton.modules.tasksets import Task
from eval_skeleton.shared.logging import LogContext, get_logger, log

_logger = get_logger("generation")


def _lookup(
    *,
    task: Task,
    candidate_model_id: str,
    condition_name: str,
    condition_messages: list[dict[str, str]],
    params: GenerationParams,
    sample_index: int,
    cache_dir: Path,
    log_ctx: LogContext | None,
) -> tuple[Path, Response | None]:
    """Return the cache path and the cached Response rebound to this call, or None on a miss."""
    key = cache_key(candidate_model_id, condition_messages, params, sample_index)
    path = cache_path(cache_dir, key)
    cached = read_cached(path, log_ctx)
    if cached is None:
        return path, None
    # Different tasks or conditions can share a key, so the id is the current call's.
    response_id = compute_response_id(task.id, candidate_model_id, condition_name, sample_index)
    return path, cached.model_copy(update={"response_id": response_id, "cache_hit": True})


def is_cached(
    *,
    candidate_model_id: str,
    condition_messages: list[dict[str, str]],
    params: GenerationParams,
    sample_index: int,
    task: Task,
    condition_name: str,
    cache_dir: Path,
    log_ctx: LogContext | None = None,
) -> Response | None:
    """Return the cached Response for this call (id rebound, `cache_hit=True`) or None.

    Never calls a provider.
    """
    _, hit = _lookup(
        task=task,
        candidate_model_id=candidate_model_id,
        condition_name=condition_name,
        condition_messages=condition_messages,
        params=params,
        sample_index=sample_index,
        cache_dir=cache_dir,
        log_ctx=log_ctx,
    )
    return hit


async def generate(
    provider: ModelProvider,
    *,
    task: Task,
    candidate_model_id: str,
    condition_name: str,
    condition_messages: list[dict[str, str]],
    params: GenerationParams,
    sample_index: int,
    cache_dir: Path,
    log_ctx: LogContext | None = None,
) -> Response:
    """Return one Response, from the cache when possible, else from `provider`.

    Non-error provider Responses are cached; error records are returned as is
    and never written. The returned `response_id` always belongs to this call.
    """
    path, hit = _lookup(
        task=task,
        candidate_model_id=candidate_model_id,
        condition_name=condition_name,
        condition_messages=condition_messages,
        params=params,
        sample_index=sample_index,
        cache_dir=cache_dir,
        log_ctx=log_ctx,
    )
    if hit is not None:
        log(_logger, logging.INFO, "generation cache hit", log_ctx)
        return hit
    response = await provider.complete(
        candidate_model_id, condition_messages, params, sample_index, log_ctx
    )
    response_id = compute_response_id(task.id, candidate_model_id, condition_name, sample_index)
    response = response.model_copy(update={"response_id": response_id, "cache_hit": False})
    if response.error is not None:
        log(_logger, logging.WARNING, f"generation failed ({response.error.kind})", log_ctx)
        return response
    try:
        write_cached(path, response)
    except OSError as exc:
        log(_logger, logging.WARNING, f"cache write failed ({type(exc).__name__})", log_ctx)
    log(_logger, logging.INFO, "generation cache miss, response stored", log_ctx)
    return response
