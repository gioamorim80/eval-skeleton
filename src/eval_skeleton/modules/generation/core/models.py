"""Pydantic models for generation: prices, responses, errors and call parameters."""

from pydantic import BaseModel, ConfigDict


class ModelPrice(BaseModel):
    """Per-token prices in USD for one model, as listed in a Price_List."""

    model_config = ConfigDict(extra="forbid")

    prompt_usd_per_token: float
    completion_usd_per_token: float


class ErrorDetail(BaseModel):
    """Why a call failed. Present on a Response only when the call failed."""

    model_config = ConfigDict(extra="forbid")

    kind: str  # for example "timeout", "http_status", "validation"
    message: str
    status_code: int | None = None


class Response(BaseModel):
    """One model response, or an error record when `error` is set."""

    model_config = ConfigDict(extra="forbid")

    response_id: str
    text: str
    model_id_returned: str | None  # None for error records
    prompt_tokens: int
    completion_tokens: int
    reported_cost_usd: float | None  # None when the provider reports no cost
    latency_s: float
    cache_hit: bool = False
    error: ErrorDetail | None = None


class GenerationParams(BaseModel):
    """Sampling parameters sent with every generation call."""

    model_config = ConfigDict(extra="forbid")

    temperature: float = 0.7
    max_tokens: int = 1024
