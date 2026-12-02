"""Judgement cache: key computation, lookup and atomic writes."""

import hashlib
import json
import logging
import os
import uuid
from pathlib import Path

from pydantic import ValidationError

from eval_skeleton.modules.generation import GenerationParams
from eval_skeleton.modules.judging.core.models import Judgement
from eval_skeleton.shared.logging import LogContext, get_logger, log

_logger = get_logger("judging")

_SUBDIR = "judging"


def cache_key(
    judge_model_id: str,
    messages: list[dict[str, str]],
    params: GenerationParams,
    rubric_hash: str,
) -> str:
    """Return the first 32 hex chars of SHA-256 over the canonical JSON of the judge call inputs.

    The key holds no sample index, Response_ID or candidate value. The messages
    embed the task prompt and response text, so the key changes when either does.
    """
    payload = json.dumps(
        [judge_model_id, messages, params.model_dump(), rubric_hash],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def cache_path(cache_dir: Path, key: str) -> Path:
    """Return `<cache_dir>/judging/<key>.json`; `cache_dir` is the `.cache` root."""
    return Path(cache_dir) / _SUBDIR / f"{key}.json"


def read_cached(path: Path, log_ctx: LogContext | None = None) -> Judgement | None:
    """Return the cached non-error Judgement at `path`, or None on a miss.

    A file that cannot be parsed, or that holds an error record, is a miss and
    logs a warning; the fresh judgement then replaces it.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        log(
            _logger,
            logging.WARNING,
            f"judge cache file unreadable ({type(exc).__name__})",
            log_ctx,
        )
        return None
    try:
        judgement = Judgement.model_validate_json(raw)
    except ValidationError:
        log(_logger, logging.WARNING, "judge cache file unparseable, treated as a miss", log_ctx)
        return None
    if judgement.error is not None:
        log(
            _logger,
            logging.WARNING,
            "judge cache file holds an error record, treated as a miss",
            log_ctx,
        )
        return None
    return judgement


def write_cached(path: Path, judgement: Judgement) -> None:
    """Write `judgement` atomically: temp file in the same directory, then `os.replace`.

    Error judgements are never written.
    """
    if judgement.error is not None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex}")
    try:
        tmp.write_text(judgement.model_dump_json(), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
