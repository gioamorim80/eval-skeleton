"""Generation response cache: key computation, lookup and atomic writes."""

import hashlib
import json
import logging
import os
import uuid
from pathlib import Path

from pydantic import ValidationError

from eval_skeleton.modules.generation.core.models import GenerationParams, Response
from eval_skeleton.shared.logging import LogContext, get_logger, log

_logger = get_logger("generation")

_SUBDIR = "generation"


def cache_key(
    model_id: str,
    messages: list[dict[str, str]],
    params: GenerationParams,
    sample_index: int,
) -> str:
    """Return the first 32 hex chars of SHA-256 over the canonical JSON of the call inputs.

    The key holds no task id, condition name or response id, so two calls with
    the same model, messages, params and sample index share one entry.
    """
    payload = json.dumps(
        [model_id, messages, params.model_dump(), sample_index],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def cache_path(cache_dir: Path, key: str) -> Path:
    """Return `<cache_dir>/generation/<key>.json`; `cache_dir` is the `.cache` root."""
    return Path(cache_dir) / _SUBDIR / f"{key}.json"


def read_cached(path: Path, log_ctx: LogContext | None = None) -> Response | None:
    """Return the cached non-error Response at `path`, or None on a miss.

    A file that cannot be parsed, or that holds an error record, is a miss and
    logs a warning; the regenerated entry then replaces it.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        log(_logger, logging.WARNING, f"cache file unreadable ({type(exc).__name__})", log_ctx)
        return None
    try:
        response = Response.model_validate_json(raw)
    except ValidationError:
        log(_logger, logging.WARNING, "cache file unparseable, treated as a miss", log_ctx)
        return None
    if response.error is not None:
        log(
            _logger, logging.WARNING, "cache file holds an error record, treated as a miss", log_ctx
        )
        return None
    return response


def write_cached(path: Path, response: Response) -> None:
    """Write `response` atomically: temp file in the same directory, then `os.replace`.

    Error responses are never written.
    """
    if response.error is not None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex}")
    try:
        tmp.write_text(response.model_dump_json(), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
