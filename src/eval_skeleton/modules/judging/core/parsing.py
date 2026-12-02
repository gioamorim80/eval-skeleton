"""Parse and validate the judge's raw reply against a rubric."""

import json
import logging
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError, create_model, field_validator

from eval_skeleton.modules.generation import ErrorDetail
from eval_skeleton.modules.judging.core.models import Judgement
from eval_skeleton.modules.tasksets import Rubric
from eval_skeleton.shared.logging import LogContext, chars, get_logger, log

logger = get_logger("judging")

# A reply that is one fenced block, with an optional language tag such as ```json.
_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*[ \t]*\r?\n?(.*?)\r?\n?[ \t]*```\s*\Z", re.DOTALL)


def strip_code_fence(raw: str) -> str:
    """Return the content of a single Markdown code fence, or `raw` unchanged if it has none."""
    match = _FENCE.match(raw)
    return match.group(1) if match else raw


def build_output_model(rubric: Rubric) -> type[BaseModel]:
    """Build the pydantic model that a judge reply must satisfy for this rubric.

    Built per call because the allowed labels and flag names come from the rubric.
    """
    labels = set(rubric.labels)
    flag_names = set(rubric.flags)

    def check_label(cls: Any, value: str) -> str:
        """Reject a label outside the rubric's closed set."""
        if value not in labels:
            raise ValueError(f"label {value!r} is not in the rubric label set")
        return value

    def check_flags(cls: Any, value: dict[str, bool]) -> dict[str, bool]:
        """Reject flag names the rubric does not define."""
        unknown = sorted(set(value) - flag_names)
        if unknown:
            raise ValueError(f"unknown flag name: {', '.join(unknown)}")
        return value

    def check_reason(cls: Any, value: str) -> str:
        """Reject an empty or whitespace-only reason."""
        if not value.strip():
            raise ValueError("reason must not be empty")
        return value

    return create_model(
        "JudgeOutput",
        __config__=ConfigDict(extra="ignore", strict=True),
        __validators__={
            "check_label": field_validator("label")(check_label),
            "check_flags": field_validator("flags")(check_flags),
            "check_reason": field_validator("reason")(check_reason),
        },
        label=(str, ...),
        flags=(dict[str, bool], ...),
        reason=(str, ...),
    )


def error_judgement(
    response_id: str,
    kind: str,
    message: str,
    *,
    latency_s: float = 0.0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    reported_cost_usd: float | None = None,
) -> Judgement:
    """Build an error Judgement carrying the given failure kind and message."""
    return Judgement(
        response_id=response_id,
        label=None,
        flags={},
        reason=None,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reported_cost_usd=reported_cost_usd,
        latency_s=latency_s,
        error=ErrorDetail(kind=kind, message=message),
    )


def parse_judge_output(
    raw: str,
    rubric: Rubric,
    response_id: str,
    *,
    latency_s: float = 0.0,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    reported_cost_usd: float | None = None,
    log_ctx: LogContext | None = None,
) -> Judgement:
    """Turn the judge's raw reply into a Judgement, or an error Judgement.

    Never raises. Every failure keeps the raw reply in `error.message` so the
    output can be inspected later. Rubric flags the judge omitted are set to False.
    """
    spend = {
        "latency_s": latency_s,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "reported_cost_usd": reported_cost_usd,
    }
    try:
        data = json.loads(strip_code_fence(raw))
        parsed = build_output_model(rubric).model_validate(data)
    except (json.JSONDecodeError, ValidationError) as exc:
        # Log the failure kind and sizes only: the exception text can quote the reply.
        kind = "json_syntax" if isinstance(exc, json.JSONDecodeError) else "schema"
        log(
            logger,
            logging.WARNING,
            f"unparseable judge output ({kind}), reply {chars(raw)}",
            log_ctx,
        )
        return error_judgement(
            response_id,
            "judge_output_invalid",
            f"{exc}\nraw output: {raw}",
            **spend,
        )
    flags = {name: False for name in rubric.flags}
    flags.update(parsed.flags)  # type: ignore[attr-defined]
    return Judgement(
        response_id=response_id,
        label=parsed.label,  # type: ignore[attr-defined]
        flags=flags,
        reason=parsed.reason,  # type: ignore[attr-defined]
        **spend,
    )
