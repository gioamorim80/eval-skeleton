"""Pydantic models, validation and typed errors for the runs module.

Everything here is data and validation. Orchestration lives in other files of
`core/`. Models that cross module boundaries are exported by `runs/__init__.py`.
"""

import math
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from eval_skeleton.modules.analysis import LengthBiasResult
from eval_skeleton.modules.generation import ModelPrice, ReasoningEffort, Response
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.tasksets import Task

# --- typed errors -----------------------------------------------------------


class RunConfigError(ValueError):
    """Raised when a Run_Config file or value is invalid; the message names the field."""


class RunRefusedError(Exception):
    """Raised by `execute_run` after a Refused_Manifest is written (or failed to write)."""

    def __init__(self, reason: str, run_id: str | None = None) -> None:
        """Keep the Refusal_Reason and the run id of the refused run."""
        super().__init__(reason)
        self.reason = reason
        self.run_id = run_id


class RefusedRunLoadError(Exception):
    """Raised by `load_run` for a refused run; holds the run id and the Refusal_Reason."""

    def __init__(self, run_id: str, reason: str | None) -> None:
        """Keep the run id and the Refusal_Reason of the refused run."""
        super().__init__(f"run {run_id} was refused: {reason}")
        self.run_id = run_id
        self.reason = reason


class RunNotFoundError(Exception):
    """Raised by `load_run` when no result file and no refused manifest match a run id."""

    def __init__(self, run_id: str) -> None:
        """Keep the run id that was not found."""
        super().__init__(f"no run found with id {run_id}")
        self.run_id = run_id


# --- number validation helpers ----------------------------------------------


def _reject_non_number(value: Any) -> Any:
    """Reject booleans and non-numbers before pydantic's lax float coercion runs."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        # ValueError, not TypeError: pydantic only turns ValueError into a field error.
        raise ValueError("must be a number")  # noqa: TRY004
    return value


Number = Annotated[float, BeforeValidator(_reject_non_number), Field(allow_inf_nan=False)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
Temperature = Annotated[
    float,
    BeforeValidator(_reject_non_number),
    Field(ge=0.0, le=2.0, allow_inf_nan=False),
]


def validate_dry_run_count(value: Any) -> int:
    """Return `value` if it is a positive integer, else raise `RunConfigError`.

    Booleans, floats and strings are rejected so `True` is never read as 1.
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise RunConfigError(f"dry_run_task_count: must be a positive integer, got {value!r}")
    return value


# --- configuration ----------------------------------------------------------


class Condition(BaseModel):
    """One prompting condition: a name and an optional system prompt file."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    system_prompt_path: str | None = None  # None means "no system prompt"


class FakeProviderSettings(BaseModel):
    """The `fake_provider` block. Defaults follow Requirement 15.16."""

    model_config = ConfigDict(extra="forbid")

    seed: Annotated[int, Field(strict=True)] = 0
    failure_rate: Annotated[
        float,
        BeforeValidator(_reject_non_number),
        Field(ge=0.0, le=1.0, allow_inf_nan=False),
    ] = 0.0
    prices: dict[str, ModelPrice] = Field(default_factory=dict)
    reports_cost: dict[str, bool] = Field(default_factory=dict)

    @field_validator("prices")
    @classmethod
    def _prices_non_negative(cls, prices: dict[str, ModelPrice]) -> dict[str, ModelPrice]:
        """Require every price to be a non-negative, finite number (15.15)."""
        for model_id, price in prices.items():
            for field in ("prompt_usd_per_token", "completion_usd_per_token"):
                value = getattr(price, field)
                if not math.isfinite(value) or value < 0:
                    raise ValueError(
                        f"prices: {field} of model {model_id!r} must be a non-negative number"
                    )
        return prices

    @model_validator(mode="after")
    def _reports_cost_has_price(self) -> "FakeProviderSettings":
        """Require every `reports_cost` key to have an entry in `prices` (15.15)."""
        for model_id in self.reports_cost:
            if model_id not in self.prices:
                raise ValueError(f"reports_cost: model {model_id!r} has no entry in prices")
        return self


class RunConfig(BaseModel):
    """The declarative description of one run (Requirement 15)."""

    model_config = ConfigDict(extra="forbid")

    taskset_path: str
    rubric_path: str
    candidate_model_ids: list[str] = Field(min_length=1)
    conditions: list[Condition] = Field(min_length=1)
    judge_model_id: str
    family_overrides: dict[str, str] = Field(default_factory=dict)
    k: PositiveInt = 3
    temperature: Temperature = 0.7
    judge_temperature: Temperature = 0.0
    max_tokens: PositiveInt = 1024
    judge_max_tokens: PositiveInt = 256
    reasoning_effort: ReasoningEffort | None = None
    judge_reasoning_effort: ReasoningEffort | None = None
    max_concurrency: PositiveInt = 8
    max_cost_usd: Annotated[Number, Field(gt=0)]
    dry_run_task_count: int | None = None
    seed: Annotated[int, Field(strict=True)] = 0
    output_dir: str
    provider: Literal["openrouter", "fake"] = "openrouter"
    fake_provider: FakeProviderSettings | None = None

    @field_validator("dry_run_task_count", mode="before")
    @classmethod
    def _dry_run_positive(cls, value: Any) -> Any:
        """Require a positive integer when a dry-run count is given (17.4)."""
        if value is None:
            return None
        try:
            return validate_dry_run_count(value)
        except RunConfigError as exc:
            raise ValueError(str(exc).split(": ", 1)[-1]) from exc

    @model_validator(mode="after")
    def _cross_checks(self) -> "RunConfig":
        """Check uniqueness, family overrides and the provider/fake_provider pairing."""
        seen: set[str] = set()
        for model_id in self.candidate_model_ids:
            if model_id in seen:
                raise ValueError(f"candidate_model_ids: duplicate model id {model_id!r}")
            seen.add(model_id)

        names: set[str] = set()
        for condition in self.conditions:
            if condition.name in names:
                raise ValueError(f"conditions: duplicate condition name {condition.name!r}")
            names.add(condition.name)

        known = {self.judge_model_id, *self.candidate_model_ids}
        for model_id, family in self.family_overrides.items():
            if not family.strip():
                raise ValueError(f"family_overrides: empty family for model {model_id!r}")
            if model_id not in known:
                raise ValueError(
                    f"family_overrides: model {model_id!r} is neither the judge "
                    "model nor a candidate model"
                )

        if self.provider == "fake" and self.fake_provider is None:
            raise ValueError("fake_provider: required when provider is 'fake'")
        if self.provider == "openrouter" and self.fake_provider is not None:
            raise ValueError("fake_provider: not allowed when provider is 'openrouter'")
        return self


def _format_validation_error(exc: ValidationError) -> str:
    """Join pydantic errors into lines that name the field (or the cross-check)."""
    lines = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"])
        msg = str(err["msg"]).removeprefix("Value error, ")
        lines.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(lines)


def parse_run_config(data: Any) -> RunConfig:
    """Validate a mapping into a `RunConfig`, raising `RunConfigError` naming the field."""
    if not isinstance(data, dict):
        raise RunConfigError("run config must be a YAML mapping")
    try:
        return RunConfig.model_validate(data)
    except ValidationError as exc:
        raise RunConfigError(_format_validation_error(exc)) from exc


def load_run_config(path: str | Path) -> RunConfig:
    """Load a Run_Config YAML file; raise `RunConfigError` naming the file or field."""
    file = Path(path)
    try:
        text = file.read_text(encoding="utf-8")
    except OSError as exc:
        raise RunConfigError(f"cannot read run config {file}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise RunConfigError(f"run config {file} is not valid YAML: {exc}") from exc
    try:
        return parse_run_config(data)
    except RunConfigError as exc:
        raise RunConfigError(f"{file}: {exc}") from exc


# --- run outputs ------------------------------------------------------------


class RunStatus(str, Enum):
    """Final state of a run (16.16, 19.2)."""

    COMPLETED = "completed"
    STOPPED_COST_CAP = "stopped_cost_cap"
    REFUSED = "refused"


class CostEstimate(BaseModel):
    """Upper-bound cost of the calls not served from cache."""

    model_config = ConfigDict(extra="forbid")

    total_usd: float
    by_model: dict[str, float]  # candidates and the judge model
    calls_not_cached: int


class RunManifest(BaseModel):
    """Provenance and cost of one run, or a Refused_Manifest when status is refused."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    created_at_utc: datetime
    git_commit: str
    status: RunStatus
    reason: str | None = None  # the Refusal_Reason; set only when status is refused
    candidate_model_ids: list[str] = Field(default_factory=list)
    judge_model_id: str | None = None
    returned_model_ids: dict[str, list[str]] = Field(default_factory=dict)
    resolved_families: dict[str, str] = Field(default_factory=dict)
    temperature: float | None = None
    max_tokens: int | None = None
    judge_temperature: float | None = None
    judge_max_tokens: int | None = None
    reasoning_effort: ReasoningEffort | None = None
    judge_reasoning_effort: ReasoningEffort | None = None
    max_concurrency: int | None = None
    k: int | None = None
    taskset_hash: str | None = None
    rubric_hash: str | None = None
    cost_cap_usd: float
    cost_estimate_usd: float | None = None
    total_cost_usd: float = 0.0
    calls_cost_reported: int = 0
    calls_cost_price_list: int = 0
    calls_cached: int = 0
    calls_not_made: int = 0  # paid calls skipped because of the cap; cache hits never count
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    latency_p50_by_model: dict[str, float] = Field(default_factory=dict)
    latency_p95_by_model: dict[str, float] = Field(default_factory=dict)
    dry_run: bool = False
    dry_run_task_count: int | None = None
    error_response_count: int = 0
    error_judgement_count: int = 0

    @model_validator(mode="after")
    def _reason_matches_status(self) -> "RunManifest":
        """Hold a reason exactly when the run was refused (19.8, 19.12)."""
        if self.status is RunStatus.REFUSED and not self.reason:
            raise ValueError("reason: required when status is 'refused'")
        if self.status is not RunStatus.REFUSED and self.reason is not None:
            raise ValueError("reason: only allowed when status is 'refused'")
        return self


class GroupTable(BaseModel):
    """Results for one Candidate_Model and Condition. Holds no Rate and no interval."""

    model_config = ConfigDict(extra="forbid")

    n: int  # Responses with no error and a non-error Judgement
    response_error_count: int
    judgement_error_count: int
    consistency: float | None  # None when no task remains after error exclusion
    consistency_error_task_count: int
    length_bias: dict[str, LengthBiasResult]


class UnitRecord(BaseModel):
    """Maps one Response_ID to the four values it came from, so a saved run can be regrouped."""

    model_config = ConfigDict(extra="forbid")

    response_id: str
    task_id: str
    candidate_model_id: str
    condition_name: str
    sample_index: int


class RunResult(BaseModel):
    """A finished run: manifest, raw responses and judgements, and Group_Tables."""

    model_config = ConfigDict(extra="forbid")

    manifest: RunManifest
    responses: list[Response]
    judgements: list[Judgement]
    # Defaults let older files load.
    tasks: list[Task] = Field(default_factory=list)
    candidate_model_ids: list[str] = Field(default_factory=list)
    condition_names: list[str] = Field(default_factory=list)
    units: list[UnitRecord] = Field(default_factory=list)
    # Nested mappings (model id, then condition name) so ids containing any
    # delimiter stay unambiguous.
    group_tables: dict[str, dict[str, GroupTable]] = Field(default_factory=dict)
