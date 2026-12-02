"""Pydantic models for judging: the judge's input and its judgement."""

from pydantic import BaseModel, ConfigDict

from eval_skeleton.modules.generation import ErrorDetail


class JudgeInput(BaseModel):
    """What judge() sees about a response. Holds no Candidate_Identity."""

    model_config = ConfigDict(extra="forbid")

    task_prompt: str
    response_text: str
    # Opaque id copied into the Judgement; never put in the prompt or cache key.
    response_id: str
    response_is_error: bool = False


class Judgement(BaseModel):
    """One judge label for one response, or an error record when `error` is set."""

    model_config = ConfigDict(extra="forbid")

    response_id: str
    label: str | None  # None for error records
    flags: dict[str, bool]
    reason: str | None
    # Spend fields describe the judge call; zero when no call was made.
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reported_cost_usd: float | None = None
    latency_s: float = 0.0
    cache_hit: bool = False
    error: ErrorDetail | None = None
