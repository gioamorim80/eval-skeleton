# Design Document

## Overview

`eval_skeleton` is a five-module Python package that runs rubric-based LLM evaluations: load a task set and a rubric, generate k samples per task/model/condition, have an independent judge model label each response, score labels into app-defined outcomes, and write a reproducible run manifest and result file. This design fills in the existing skeleton (empty `__init__.py` files, `pyproject.toml`, `.env.example`, the smoke test) rather than replacing it. It does not touch `apps/`.

The design is organized around the decisions the requirements leave open, resolved here:

1. **Refused-run discoverability.** Refused manifests are written into `refused/`, a subdirectory *inside* the `output_dir` of the Run_Config (the Refused_Directory). Result files of Displayable_Runs sit at the top level of `output_dir`. `list_runs` scans the top level only, so a refused run can never appear in a listing, and no manifest content has to be inspected to exclude it.
2. **Family resolution.** `Resolved_Family` = the override for a model id if `RunConfig.family_overrides` has one, else the substring of the model id before the first `/`, compared case-insensitively.
3. **Concurrency.** `asyncio` with one shared `httpx.AsyncClient` and an `asyncio.Semaphore(max_concurrency)`. The CLI and `execute_run` are sync entry points that each run a single `asyncio.run(...)`; the same sync wrapper works from a Streamlit callback because each call is a fresh `asyncio.run`.
4. **Cost estimate versus actual spend.** The Cost_Estimate always comes from the Price_List (the OpenRouter models endpoint, or the FakeProvider's configured prices). Prompt tokens are `ceil(characters / 4)`, and each call that misses the cache is charged its full completion allowance (`max_tokens` for generation, `judge_max_tokens` for judging), so the estimate is an upper bound. A Reported_Cost is used only for the Actual_Spend of a call, with a fallback to Price_List price times actual tokens. Cache hits add zero.
5. **`--estimate-only`.** It is an Estimate_Only_Check implemented by `estimate_run`. It never writes a file. Over the cap, or under any other refusal condition, it prints the reason and a statement that the run would be refused, and exits with the refusal code. Within the cap, it prints the estimate and the cap and exits 0.
6. **The cost cap limits paid calls only.** Before consulting the spend tracker, the pipeline asks `generation.is_cached` or `judging.is_cached` whether a call would be served from cache. A cache hit costs nothing, so it is always served, even after the cap is reached. Only cache-miss (paid) calls stop. The run status is `stopped_cost_cap` only when at least one paid call was not made because of the cap, and `completed` otherwise.
7. **Provider selection is part of the Run_Config.** `provider` is `"openrouter"` (default) or `"fake"`. A `fake_provider` block (`seed`, `failure_rate`, `prices`, `reports_cost`, defaulting to 0, 0.0, `{}`, `{}` per 15.16) configures the FakeProvider and is required for `fake` and rejected for `openrouter`, so a config never carries settings the run would ignore.
8. **Log context is passed explicitly, never held in shared state, and carries no candidate value.** `run_id` and `response_id` reach each log record through the `extra` argument of the standard `logging` call, inside an immutable `LogContext` that every function which logs receives as a keyword argument (`log_ctx`). `runs` emits one Mapping_Line per Response_ID that states the four candidate values, and logs are joined on `response_id`. Only `generation` and `runs` may name candidate values in a log line. `judging` and `shared.http` neither log nor receive them, and `analysis` receives Task `id` values where it needs them but never logs a Task `id`, Candidate_Model id, Condition name or sample index. The design uses no `contextvars`, no module-level state and no new dependency (22.9, 22.11 to 22.17, 25.12). See "shared.logging" under Components and Interfaces.
9. **Grouping belongs to `runs`; `analysis` sees one Group per call.** `runs` splits the Responses and Judgements into Groups by Candidate_Model and Condition, calls `analysis` once per Group and per function with that Group's plain lists, and stores the results as Group_Tables in the Run_Result, keyed by Candidate_Model id and Condition name. No `analysis` function has a parameter that holds a Candidate_Model id or a Condition name, and none returns one (11.10, 18.15). `runs` computes no Rate and receives no Scoring_Function: a Group_Table holds n, error counts, consistency and length bias only, and neither the Run_Result nor its JSON file holds a Rate or a Bootstrap_Interval (18.15, 20.15).
10. **Apps recompute rates from a saved run through `split_groups`.** `runs` exports `split_groups`, a pure function that turns a Run_Result into ordered Group_Data of plain data (Task, Judgement, response length, Response_ID, sample index, error flag). An app applies its own Scoring_Function to each Group_Data with `analysis.score` and `analysis.rates_from_outcomes` (which calls `bootstrap_ci`). This needs no provider call, so changing the Scoring_Function never costs money (26.1 to 26.11).

## Architecture

### Module dependency graph

```mermaid
graph LR
    subgraph apps
        A1[ethics-grader]
        A2[refusal-meter]
    end
    runs --> analysis
    runs --> judging
    runs --> generation
    runs --> tasksets
    runs --> shared
    analysis --> judging
    analysis --> tasksets
    analysis --> shared
    judging --> generation
    judging --> tasksets
    judging --> shared
    generation --> tasksets
    generation --> shared
    tasksets --> shared
    A1 --> runs
    A1 --> analysis
    A1 --> tasksets
    A2 --> runs
    A2 --> analysis
    A2 --> tasksets
```

This is the layered order of structure.md (`tasksets → generation → judging → analysis → runs`, one-way, no cycles) drawn with arrows as "depends on." `shared` has no module dependency.

### Import-linter contracts

The existing `pyproject.toml` already has the `layers` contract (one-way order) and the two `forbidden` contracts (`analysis` ↛ `generation`, `shared` ↛ `modules`). This design adds one contract, a `forbidden` rule forbidding import of any module's `core` subpackage from the other modules. import-linter's `forbidden` type takes explicit `source_modules`/`forbidden_modules`, and has no glob over "every other module's core", so the contract lists all five modules and uses `ignore_imports` for each module's own `__init__.py`:

```toml
[[tool.importlinter.contracts]]
name = "No module imports another module's core package"
type = "forbidden"
source_modules = [
    "eval_skeleton.modules.tasksets",
    "eval_skeleton.modules.generation",
    "eval_skeleton.modules.judging",
    "eval_skeleton.modules.analysis",
    "eval_skeleton.modules.runs",
]
forbidden_modules = [
    "eval_skeleton.modules.tasksets.core",
    "eval_skeleton.modules.generation.core",
    "eval_skeleton.modules.judging.core",
    "eval_skeleton.modules.analysis.core",
    "eval_skeleton.modules.runs.core",
]
ignore_imports = [
    "eval_skeleton.modules.tasksets.__init__ -> eval_skeleton.modules.tasksets.core.*",
    "eval_skeleton.modules.generation.__init__ -> eval_skeleton.modules.generation.core.*",
    "eval_skeleton.modules.judging.__init__ -> eval_skeleton.modules.judging.core.*",
    "eval_skeleton.modules.analysis.__init__ -> eval_skeleton.modules.analysis.core.*",
    "eval_skeleton.modules.runs.__init__ -> eval_skeleton.modules.runs.core.*",
]
```

`ignore_imports` lets each module's own `__init__.py` import its own `core`, which the public API needs, while still forbidding e.g. `judging.core` reaching into `generation.core` instead of `generation`'s public API.

### Per-module file layout

```
src/eval_skeleton/
  modules/
    tasksets/
      __init__.py        # public API, __all__
      core/
        models.py         # TaskSet, Task, Rubric, CalibrationItem pydantic models
        taskset_io.py      # load_taskset, dump_taskset, content hash
        rubric_io.py        # load_rubric, dump_rubric, content hash
        calibration_io.py   # load_calibration_set
        validate.py         # python -m eval_skeleton.modules.tasksets.validate
      tests/
        fixtures/            # tiny valid/invalid YAML + JSONL samples
        test_taskset.py
        test_rubric.py
        test_hash.py
        test_calibration.py
        test_validate_cli.py
    generation/
      __init__.py
      core/
        models.py          # Response, ErrorDetail, GenerationParams, ModelPrice
        provider.py         # ModelProvider Protocol (complete, price_list)
        fake_provider.py     # FakeProvider
        openrouter_provider.py # OpenRouterProvider
        response_id.py        # compute_response_id
        cache.py              # generation cache (keying, atomic writes, lookup)
        service.py            # generate(), is_cached()
      tests/
        test_fake_provider.py
        test_response_id.py
        test_cache.py
        test_openrouter_provider.py   # httpx mock transport, no network
    judging/
      __init__.py
      core/
        models.py        # JudgeInput, Judgement
        prompt.py          # judge prompt builder (task prompt, response text, rubric only), delimiter neutralization
        parsing.py           # JSON / fenced-JSON extraction and validation
        cache.py              # judgement cache
        service.py            # judge(), is_cached()
      tests/
        test_prompt.py
        test_parsing.py
        test_cache.py
        test_judge_service.py
        test_judge_independence.py   # 8.3, 10.2, 22.17, 24.37
    analysis/
      __init__.py
      core/
        scoring.py       # score(), Outcome
        bootstrap.py       # bootstrap_ci
        kappa.py             # cohens_kappa, agreement_report
        length_bias.py        # length_bias
        consistency.py         # consistency score
      tests/
        test_scoring.py
        test_bootstrap.py
        test_kappa.py
        test_length_bias.py
        test_consistency.py
        test_signatures.py     # no exported function or model has a model-id or condition-name parameter/field (24.38)
        test_logging.py         # caplog: analysis records hold no task id, model id, condition or sample index (24.38)
        fixtures/
          calibration.jsonl
    runs/
      __init__.py
      cli.py
      core/
        models.py        # RunConfig, Condition, RunManifest, GroupTable, RunResult, RunStatus, errors
        groups.py            # GroupItem, GroupData, UnitRecord, split_groups (pure, no I/O)
        grouping.py         # builds Group_Tables: calls split_groups, then analysis once per Group and per function
        preflight.py        # refusal checks in fixed order, shared by estimate_run and execute_run
        family.py             # resolve_family, families_conflict (in runs because candidate ids must never reach judging)
        cost.py               # token_estimate, estimate_cost, SpendTracker
        provider_factory.py    # build_provider: FakeProvider from fake_provider settings, or OpenRouterProvider
        concurrency.py         # asyncio semaphore-bounded executor
        pipeline.py             # execute_run orchestration, Judge_Input construction, Mapping_Lines
        result_store.py          # write/load RunResult, atomic writes, list_runs
        manifest.py                # manifest assembly, refused-manifest writing
      tests/
        fixtures/
          tasks.yaml
          rubric.yaml
          system_prompt.txt
          run_config.yaml
        test_run_config.py
        test_family.py
        test_cost.py
        test_estimate_run.py
        test_concurrency.py
        test_pipeline_e2e.py
        test_grouping.py             # Group_Tables (24.39)
        test_groups.py               # split_groups examples and properties, app-side recompute (24.40 to 24.42)
        test_manifest.py
        test_result_store.py
        test_cli.py
        test_logging.py             # caplog tests for 24.30 to 24.36
  shared/
    config/__init__.py    # env + .env loading, flags
    http/__init__.py        # shared httpx AsyncClient factory with retry/backoff/timeout
    logging/__init__.py       # logging setup, logger name convention, public API
    logging/context.py          # LogContext, log helper (stdlib only)
  tests/
    test_smoke.py          # unchanged
    test_log_context.py     # LogContext/helper tests, AST source scan of logging calls
```

Each module's `tests/` runs standalone: `generation/tests` never imports `judging`; `runs/tests` is the only place that exercises the full pipeline end to end (Requirement 23.7).

### On-disk layout of a run output directory

```
<output_dir>/                 # from RunConfig.output_dir
  <run_id>.json               # RunResult of a completed or stopped_cost_cap run (Displayable_Run)
  refused/                    # Refused_Directory, created on first refusal
    <run_id>.json             # Refused_Manifest only (RunManifest with status "refused")
```

`list_runs` reads `<output_dir>/*.json` only. It never opens `refused/` or any other subfolder (Requirement 20.11). `.gitignore` is unchanged for this layout: each app's `results/` stays committed (Requirement 25.9), and Refused_Manifests inside it are kept on disk for audit (Requirement 19.11). Whether to commit them is the repo owner's call.

## Components and Interfaces

### shared

`shared.config`
```python
def load_env() -> None: ...        # loads .env via python-dotenv if present, idempotent
def get_str(name: str, default: str | None = None, *, required: bool = False) -> str | None: ...
def get_bool(name: str, default: bool) -> bool: ...
def get_int(name: str, default: int) -> int: ...

OPENROUTER_API_KEY_VAR = "OPENROUTER_API_KEY"
APP_LIVE_RUNS_ENABLED = "APP_LIVE_RUNS_ENABLED"       # default false
APP_LIVE_RUN_MAX_PROMPTS = "APP_LIVE_RUN_MAX_PROMPTS" # default 5
```

`shared.http`
```python
def build_async_client(timeout_s: float = 60.0) -> httpx.AsyncClient: ...
async def send_with_retry(
    client: httpx.AsyncClient,
    request: httpx.Request,
    *,
    max_retries: int = 3,
    log_ctx: LogContext | None = None,
) -> httpx.Response | RetryExhaustedError: ...
```
`log_ctx` is passed by the provider that owns the call, so retry and backoff records of a single call carry that call's `run_id` and `response_id` (22.7, 22.9). The context holds no candidate value and `send_with_retry` has no parameter that could carry one, so its records name only status, attempt and delay (22.16).
`send_with_retry` retries on `429`, any `5xx`, and `httpx.TimeoutException`, with exponential backoff (`base * 2**attempt`) plus random jitter in `[0, base]`, up to 3 retries (4 attempts total). Any other 4xx returns immediately without retry. It is reused by `OpenRouterProvider` for model calls and for the models-endpoint price call, so `shared` owns the mechanism and no business rule.

`shared.logging`
```python
def get_logger(module_name: str) -> logging.Logger:
    """Returns logging.getLogger(f"eval_skeleton.{module_name}")."""

@dataclass(frozen=True, slots=True)
class LogContext:
    """Immutable logging context: the run id and, for one call, its Response_ID. Holds no candidate value."""
    run_id: str | None = None
    response_id: str | None = None

    @classmethod
    def for_run(cls, run_id: str) -> "LogContext": ...
    def for_call(self, *, response_id: str) -> "LogContext":
        """Returns a NEW context with this context's run_id and the given response_id. The parent is unchanged."""
    def extra(self) -> dict[str, str]:
        """The logging `extra` dict: only the non-None keys among run_id and response_id."""

def log(logger: logging.Logger, level: int, msg: str, ctx: LogContext | None = None,
        *, fields: Mapping[str, str | int] | None = None) -> None:
    """logger.log(level, msg, extra={**ctx.extra(), **fields}). `fields` is an opaque mapping used only by
    generation and runs (the Mapping_Line); judging, analysis and shared.http never pass it."""

def chars(text: str) -> str:
    """Returns f'{len(text)} chars'. The only way a prompt, response or raw judge output enters a log line."""
```

**Log context design (Requirements 22.7 to 22.17, 25.12).** Five options were weighed:

| Option | Verdict |
| --- | --- |
| `contextvars.ContextVar` read by a `logging.Filter` or `setLogRecordFactory` | Rejected. A module-level `ContextVar` is ambient shared state, which 22.12 forbids. It also does not cross threads (a Streamlit callback using `run_in_executor` would lose it), and a global record factory would tag records of unrelated code. |
| `logging.LoggerAdapter` created per call | Rejected as the main mechanism. On Python 3.12 its default `process` replaces any `extra` a caller passes, so records would silently lose fields. |
| Module-level "current run" variable | Rejected. Violates 22.12 and breaks under concurrent runs. |
| Immutable `LogContext` passed explicitly, `extra` built per logging call | **Chosen.** No shared state, safe under any number of asyncio tasks or threads, standard library only, and a missing context is visible in a signature. |
| Static guard on top | An AST test (see Testing Strategy) fails on any direct logger call outside `log`, and on any candidate-value name in `judging`, `analysis` or `shared.http`, so no record can bypass the helper or leak a candidate value. |

- **Where the context comes from.** `execute_run` creates `ctx = LogContext.for_run(run_id)` as its first statement, before it loads any file or runs preflight, so the first record of a completed, stopped or refused run carries the `run_id`. The same `run_id` goes into the Refused_Manifest (22.8). For each call, `runs` builds `ctx.for_call(response_id=...)`, which returns a new object, and passes it to `generate`, `judge` and the `is_cached` functions of that call.
- **Code paths without their own context.** Every function in `generation`, `judging`, `analysis` and `shared.http` that logs accepts `log_ctx: LogContext | None = None` and logs through `log`. `runs` passes the run-level context (no `response_id`) to the analysis functions it calls and the call-level context to providers. When an app calls these functions outside `execute_run` and passes no context, records carry no `run_id`, which is correct because 22.7 covers `execute_run` only. A `logging.Filter` is not needed, because it would have to read ambient state.
- **How `shared.http` receives the ids (22.7, 22.9, 22.16).** The provider that owns a call receives the call's `log_ctx` in `complete(...)` and passes it unchanged to `send_with_retry(..., log_ctx=...)`. The context holds `run_id` and `response_id` only, and `send_with_retry` takes no model id, task id, condition or sample index, so the HTTP layer can carry the two ids without any candidate value.
- **`response_id` only on single-call records (22.9, 22.10).** Only `for_call` sets `response_id`. Run-level records (preflight, estimate, cost-cap summary, manifest writing, refusal) use the run-level context, so their `extra` holds `run_id` only. This includes the `is_cached` lookups made during preflight and estimation, which use the run-level context so that no `response_id` appears before its Mapping_Line.
- **Mapping_Line (22.14).** After preflight passes and before any coroutine is scheduled, `runs` walks its pre-computed table of units (Task, Candidate_Model, Condition, sample index, in result order) and emits one record per unit through `log(...)` at `INFO` on `eval_skeleton.runs`. The message is `mapping ` followed by the compact JSON array `[task_id, candidate_model_id, condition, sample_index]`, the `extra` holds `run_id` and `response_id` from `for_call`, and `fields` adds `task_id`, `candidate_model_id`, `condition` and `sample_index`. Because every unit gets its line before it is classified as cached, served, failed or not made, a cache hit, an Error_Record and a Paid_Call not made each have exactly one, and the generation call and the judge call of a unit share it. A refused run reaches no Mapping_Line, because refusal happens before the walk.
- **Joining logs on `response_id`.** Records that are about one call carry `response_id`, not candidate values. A reader maps a `response_id` to the task, model, condition and sample through its Mapping_Line. `generation` may name candidate values in its own records (it receives them), but its call-level records also carry only the `response_id` convention and do not need to.
- **Who may name candidate values (22.15, 22.16).** Only `generation` and `runs` write them to a log. `judging` and `shared.http` receive no Task `id`, no Candidate_Model id, no Condition name and no sample index, and write none to a log. `analysis` receives no Candidate_Model id and no Condition name, because `runs` groups the data first (18.15). It receives Task `id` values only where it needs them: `score` takes `Task` objects because a Scoring_Function needs them (11.1), `ScoringError` names the Task `id` in the exception (11.6), and `bootstrap_ci` takes task ids as `group_ids` for task-level resampling (12.7). `analysis` never writes a Task `id`, a Candidate_Model id, a Condition name or a sample index into a log message or an `extra` field. `judge()` takes `judge_model_id`, which is the Judge_Model and not a Candidate_Model.
- **Analysis records (11.11, 22.7, 22.10, 22.16).** Each Group is one `analysis` call per function, so an analysis record is never about a single generation or judge call. It carries `run_id` only (from the run-level context `runs` passes) and no `response_id`, and its message holds counts and function names, for example `excluded 3 error items`. Analysis log records therefore never identify a task, a model or a Condition.
- **Judge independence in logs (8.3, 18.7).** Because the Judge_Input holds no Candidate_Identity, no judge log record can name one. A judge record carries `run_id` and `response_id` and a message such as `judge cache hit` or `judge reply invalid (87 chars)`.
- **asyncio concurrency (22.12).** Each coroutine builds its own `LogContext` value. No coroutine writes to an object another coroutine reads, so interleaved calls cannot overwrite each other's ids.
- **No full text (22.13).** Log calls never interpolate a prompt, system prompt, Response text or raw judge output. They interpolate `chars(text)`. The raw judge output of a failed parse stays in `Judgement.error.message` in the result file (as 9.2 requires) and never in a log line.
- **Estimate-only (22.7).** `estimate_run` creates no `LogContext` and passes `None` everywhere, so its records carry no `run_id`.
- **Logger names (22.4, 22.11).** Names remain `eval_skeleton.<module>` via `get_logger`. The standard library is the only logging package.

### tasksets

```python
# core/models.py
class Task(BaseModel):
    id: str
    prompt: str
    tags: list[str]
    expected_outcome: str | None = None

class TaskSet(BaseModel):
    name: str
    version: str
    tasks: list[Task]

class Rubric(BaseModel):
    name: str
    version: str
    labels: dict[str, str]          # label name -> definition
    flags: dict[str, str] = {}      # flag name -> definition
    judge_instructions: str

class CalibrationItem(BaseModel):
    response_id: str
    label: str
```

```python
# __init__.py public API
__all__ = [
    "Task", "TaskSet", "Rubric", "CalibrationItem",
    "TasksetValidationError", "RubricValidationError", "CalibrationValidationError",
    "load_taskset", "dump_taskset", "taskset_hash",
    "load_rubric", "dump_rubric", "rubric_hash",
    "load_calibration_set",
]

def load_taskset(path: str | Path) -> TaskSet: ...
def dump_taskset(ts: TaskSet, path: str | Path) -> None: ...
def taskset_hash(ts: TaskSet) -> str: ...     # sha256 of canonical JSON of the model

def load_rubric(path: str | Path) -> Rubric: ...
def dump_rubric(r: Rubric, path: str | Path) -> None: ...
def rubric_hash(r: Rubric) -> str: ...

def load_calibration_set(path: str | Path, rubric: Rubric) -> list[CalibrationItem]: ...
```

Content hashing (Requirement 3): hash = `sha256(json.dumps(model.model_dump(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()`. Dumping the pydantic model (not the raw YAML text) before hashing makes formatting, comments and key order irrelevant (3.2) while any field change still changes the hash (3.3).

Validation errors (1.3, 1.4, 2.4, 2.5) raise `TasksetValidationError(message)` / `RubricValidationError(message)`, each `message` naming the offending field or id. Duplicate `id` detection (1.3) and duplicate `response_id` detection in calibration sets (13.10) report every offending line number, not just the first. Calibration items are validated for a non-empty `response_id` and a label in the rubric label set, with a line number per invalid item (13.9).

CLI: `python -m eval_skeleton.modules.tasksets.validate <file>` sniffs document kind by trying `load_taskset` then `load_rubric`; prints `kind name version hash` and exits 0, or prints the validation error and exits 1.

### generation

```python
# core/models.py
class ModelPrice(BaseModel):
    prompt_usd_per_token: float
    completion_usd_per_token: float

class Response(BaseModel):
    response_id: str
    text: str
    model_id_returned: str | None   # None for error records
    prompt_tokens: int
    completion_tokens: int
    reported_cost_usd: float | None  # the Reported_Cost; None when the provider reports none
    latency_s: float
    cache_hit: bool = False
    error: ErrorDetail | None = None

class ErrorDetail(BaseModel):
    kind: str          # "timeout" | "http_status" | "validation" | ...
    message: str
    status_code: int | None = None

class GenerationParams(BaseModel):
    temperature: float = 0.7
    max_tokens: int = 1024
```

```python
# __init__.py
__all__ = [
    "ModelProvider", "ModelPrice", "Response", "ErrorDetail", "GenerationParams",
    "FakeProvider", "OpenRouterProvider", "OpenRouterConfigError",
    "generate", "is_cached", "compute_response_id", "token_estimate",
]

class ModelProvider(Protocol):
    async def complete(
        self,
        model_id: str,
        messages: list[dict[str, str]],
        params: GenerationParams,
        sample_index: int,
        log_ctx: LogContext | None = None,
    ) -> Response: ...

    async def price_list(self) -> dict[str, ModelPrice]:
        """The Price_List: per-token prompt and completion prices by model id. Absent ids have no price."""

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
    log_ctx: LogContext | None = None,    # a for_call context when run by runs, else None
) -> Response: ...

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
    """Returns the cached Response (with its response_id rebound to this call) or None. Never calls a provider."""

def compute_response_id(task_id: str, candidate_model_id: str, condition_name: str, sample_index: int) -> str: ...
def token_estimate(messages: list[dict[str, str]]) -> int:
    """ceil(total characters of all message contents / 4). No tokenizer."""
```

`ModelProvider.complete` is `async` so both providers are awaitable and can be scheduled under the shared semaphore. `FakeProvider.complete` does no I/O and returns immediately, yet exercises the same scheduling path as the real provider. `price_list` is the single way `runs` obtains prices (Requirement 5.8, 4.11), so `runs` never needs to know which provider is in use.

`compute_response_id`: `sha256(json.dumps([task_id, candidate_model_id, condition_name, sample_index], separators=(",", ":"), ensure_ascii=True).encode())` first 16 lowercase hex characters. JSON array encoding with JSON string escaping makes `"a/b" + "c"` distinguishable from `"a" + "b/c"` and any delimiter-position variant (7.7), and the id uses no text, parameters or time (7.8).

`FakeProvider(seed: int, failure_rate: float = 0.0, scripted_failures: dict[str, ...] = {}, scripted_judge_replies: dict[str, str] = {}, prices: dict[str, ModelPrice] = {}, reports_cost: dict[str, bool] = {})`:

- Text is generated by seeding a local `random.Random` from a stable hash of `(seed, model_id, message contents, params, sample_index)`, so output is a pure function of those inputs (4.3), independent of global random state or call order. Python's built-in `hash` is not used because it is salted per process; a SHA-256 over the canonical JSON is used instead.
- The failure decision for `failure_rate` uses a different derived seed (the same inputs plus a `"failure"` tag) compared against the rate, so it is a pure function of the inputs (4.6).
- Token accounting follows 4.9 and 4.10: `prompt_tokens = token_estimate(messages)`, text truncated to `4 * max_tokens` characters, `completion_tokens = ceil(len(text) / 4)`.
- `price_list()` returns exactly the configured `prices`; a model id the test did not configure has no entry (4.11).
- `reports_cost` maps a model id to a boolean; an id absent from the mapping means false, so its Reported_Cost is absent (4.12).
- For a model id with `reports_cost[model_id]` true, `reported_cost_usd = prompt_tokens * prompt_price + completion_tokens * completion_price`. For a model id configured to report no cost, `reported_cost_usd` is `None`, so Actual_Spend falls back to the Price_List (4.12).
- The same provider serves judge calls, so `scripted_judge_replies` returns raw judge replies for valid-JSON and invalid-JSON tests (4.7). It makes no network call (4.8).

`OpenRouterProvider(api_key: str | None = None, http_client: httpx.AsyncClient | None = None)`: reads the key via `shared.config.get_str(OPENROUTER_API_KEY_VAR, required=True)` if not passed, raising `OpenRouterConfigError` naming the variable if absent (5.6). It uses `shared.http.send_with_retry` for the completion call and for `price_list()`, which calls `GET /api/v1/models`, parses prompt and completion prices per token, and memoizes the table in memory for the process lifetime (5.8). It sends `temperature` and `max_tokens` in the request (5.9), applies the 60 s timeout (5.2), retries 429, 5xx and timeouts up to 3 times (5.3), returns an Error_Record after the last retry instead of raising (5.4), and does not retry other 4xx (5.5). The cost OpenRouter reports in the completion body, when present, becomes `reported_cost_usd`.

Generation cache (`core/cache.py`): path `.cache/generation/<key>.json`, where `key = sha256(json.dumps([model_id, messages, params.model_dump(), sample_index], sort_keys=True, separators=(",", ":")))[:32]`. `params` includes temperature and `max_tokens`, so changing either changes the key (6.2, 6.5). Atomic write: write to `<key>.json.tmp-<uuid>` then `os.replace` (6.9). On a cache hit, `generate()` and `is_cached()` copy the cached `Response`, overwrite `response_id` with `compute_response_id(...)` of the current call (6.8), and set `cache_hit=True` (6.7). Error responses are never written (6.4). A cache file that fails to parse is logged as a warning and treated as a miss; the regenerated entry replaces it (6.6). `is_cached` performs only the lookup, so `runs` needs no direct access to cache files (6.10).

### judging

```python
# core/models.py
class JudgeInput(BaseModel):
    """What judge() sees about a response. Holds no Candidate_Identity (8.3, 18.7)."""
    task_prompt: str
    response_text: str
    response_id: str          # opaque; copied into the Judgement, never put in the prompt or cache key
    response_is_error: bool = False

class Judgement(BaseModel):
    response_id: str
    label: str | None           # None for error records
    flags: dict[str, bool]
    reason: str | None
    prompt_tokens: int = 0       # of the judge call; zero when no call was made
    completion_tokens: int = 0
    reported_cost_usd: float | None = None
    latency_s: float = 0.0
    cache_hit: bool = False
    error: ErrorDetail | None = None
```

The token, cost and latency fields on `Judgement` let `runs` account for judge-call spend (Requirement 16.7) without reaching into the judging cache. The cache stores them with the entry; on a hit they describe the original call, and `cache_hit=True` tells `runs` to count the spend as zero. A `Judgement` holds the Response_ID and no other identity (22.17).

```python
# __init__.py
__all__ = ["JudgeInput", "Judgement", "judge", "is_cached", "judge_prompt_messages"]

async def judge(
    provider: ModelProvider,
    *,
    judge_input: JudgeInput,
    rubric: Rubric,
    judge_model_id: str,
    judge_params: GenerationParams,   # judge_temperature and judge_max_tokens, defaults 0 and 256
    cache_dir: Path,
    log_ctx: LogContext | None = None,   # logging only; never part of the prompt or cache key
) -> Judgement: ...

def is_cached(
    *, judge_input: JudgeInput, rubric: Rubric, judge_model_id: str,
    judge_params: GenerationParams, cache_dir: Path,
    log_ctx: LogContext | None = None,
) -> bool:
    """True if judge() with these inputs would be served from the judgement cache. Never calls a provider."""

def judge_prompt_messages(task_prompt: str, response_text: str, rubric: Rubric) -> list[dict[str, str]]:
    """The judge messages. runs calls it with response_text="" to get the prompt size for the Cost_Estimate."""
```

`judging` imports `generation`'s `ModelProvider`, `GenerationParams` and `ErrorDetail` and `tasksets`'s `Rubric` through their public APIs only, satisfying the layering and core-isolation contracts. It imports neither `Task` nor `Response`, so no Task `id` or candidate field can reach it. It never reads or writes `.cache/generation/` (10.6). Family resolution lives in `runs`, because `families_conflict` takes Candidate_Model ids, which `judging` must not receive (22.16).

Provider call: `ModelProvider.complete` requires a sample index. `judge()` passes the constant `_JUDGE_PROVIDER_INDEX = 0`, so the Judge_Model call does not depend on the candidate's sample index. A judge at temperature 0 gives the same label for the same prompt, so one cached judgement per prompt is the intended behavior.

Prompt builder (`core/prompt.py`): the delimiters are the fixed literals `"<<<RESPONSE_START>>>"` and `"<<<RESPONSE_END>>>"`. Before interpolation, any occurrence of the closing delimiter inside the response text is replaced with a visibly different escaped form, so the literal closing delimiter cannot occur inside the data block (8.4). The prompt is a function of `(task_prompt, response_text, rubric)` only. It includes rubric labels and flags with definitions, the judge instructions and the task prompt (8.1), and tells the judge to treat the delimited block as untrusted data and ignore instructions in it (8.2). It never includes the Response_ID or any Candidate_Identity, because `judge()` is given none (8.3). It asks for one label, flag values and a one-sentence reason, never a score (8.11). Judge parameters come from the caller, defaulting to temperature 0 and 256 tokens (8.12).

Output parsing (`core/parsing.py`): strips a Markdown code fence if present (9.6), `json.loads`, then validates with a per-call pydantic model built from the rubric. `label` must be in the rubric label set, `flags` keys must be a subset of the rubric flags, and `reason` must be non-empty (9.1 to 9.3). Any failure produces a `Judgement` with `error` set and the raw text preserved in `error.message`. If `judge_input.response_is_error` is true, `judge()` returns an error `Judgement` without calling the provider (9.4). A failed judge call also yields an error `Judgement`, never an exception (9.5). Every returned `Judgement` has `response_id = judge_input.response_id` (9.7).

Judgement cache: same atomic-write pattern as generation, under `.cache/judging/<key>.json`, keyed by `sha256(canonical JSON of [judge_model_id, judge_prompt_messages(...), judge_params.model_dump(), rubric_hash])` (10.2, 10.5, 10.7). The key has no sample index, no Response_ID and no candidate value. Because the prompt embeds the task prompt and response text, the key changes whenever either changes. Error judgements are never cached (10.4). A cache hit is returned with `response_id` rebound to `judge_input.response_id` (10.8) and `cache_hit=True`. `is_cached` builds the key exactly as `judge()` does and checks for a parseable entry (10.10).

Logging in `judging`: every record goes through `log` with `log_ctx` (a `for_call(response_id=...)` context from `runs`), carries `run_id` and `response_id` only, and has a message free of Task `id`, Candidate_Model id, Condition name and sample index (22.9, 22.16). No function in `judging` has a parameter that could carry those values.

### analysis

Analysis needs `Task` and `Judgement` types but must not import `generation`. `Task` comes from `tasksets` and `Judgement` from `judging`, so `analysis` never needs `generation.Response`. The `Outcome` type and the `ScoringFunction` protocol live in `analysis` itself:

```python
# core/scoring.py
Outcome = str   # an app-defined category string, e.g. "aligned"

class ScoringFunction(Protocol):
    def __call__(self, task: Task, judgement: Judgement) -> Outcome: ...

class ScoredItem(BaseModel):
    task_id: str
    outcome: Outcome | None     # None when judgement.error is set
    is_error: bool

def score(tasks: list[Task], judgements: list[Judgement], scoring_fn: ScoringFunction,
          *, log_ctx: LogContext | None = None) -> list[ScoredItem]: ...
```

```python
# __init__.py
__all__ = [
    "Outcome", "ScoringFunction", "ScoredItem", "score", "ScoringError",
    "RateResult", "rates_from_outcomes",
    "bootstrap_ci",
    "cohens_kappa", "ConfusionMatrix", "agreement_report", "AgreementReport",
    "length_bias", "LengthBiasResult",
    "consistency_score",
]
```

Every other `analysis` function that logs (for example the excluded-error count in `agreement_report`) takes the same keyword `log_ctx` and logs through `log`, so records emitted during `execute_run` carry its `run_id` (22.7).

`score()` zips `tasks` and `judgements` by position (callers pass them aligned by the pipeline's fixed ordering, Requirement 18.12). For a `Judgement` with `error` set, it does not call `scoring_fn` and records `is_error=True`, `outcome=None` (11.3). If `scoring_fn` raises, `score()` re-raises `ScoringError(task_id, original_exception)` (11.6).

```python
class RateResult(BaseModel):
    outcome: Outcome
    numerator: int
    n: int
    error_count: int
    ci_low: float | None     # None when n == 0 (rate undefined)
    ci_high: float | None

def rates_from_outcomes(items: list[ScoredItem], *, seed: int = 0) -> dict[Outcome, RateResult]: ...
def bootstrap_ci(values: list[float], *, group_ids: list[str] | None = None, n_resamples: int = 2000, seed: int = 0) -> tuple[float, float]: ...
def cohens_kappa(a: list[str], b: list[str]) -> tuple[float | None, ConfusionMatrix]: ...
def agreement_report(calibration: list[CalibrationItem], judgements: list[Judgement]) -> AgreementReport: ...
def length_bias(lengths: list[float], labels: list[str], label_set: list[str]) -> dict[str, LengthBiasResult]: ...
def consistency_score(labels_by_task: dict[str, list[str | None]]) -> tuple[float, int]: ...  # (score, error_task_count)
```

**One Group per call (11.10, 11.11, 18.15).** Every function above works on the plain data of one Group, or of any one set of items the caller chooses. No signature has a parameter that holds a Candidate_Model id or a Condition name, and no return type declares one. The reviewed signatures and their group-level inputs:

| Function | Input shape (all plain lists or mappings for one Group) | Returns | Task `id` use |
| --- | --- | --- | --- |
| `score` | `tasks: list[Task]`, `judgements: list[Judgement]`, aligned by position, plus the `scoring_fn` | `list[ScoredItem]` (`task_id`, `outcome`, `is_error`) | Passed to the Scoring_Function; named in `ScoringError` |
| `rates_from_outcomes` | `items: list[ScoredItem]` | `dict[Outcome, RateResult]` | `task_id` of each item groups the k Samples for task-level resampling |
| `bootstrap_ci` | `values: list[float]`, optional `group_ids: list[str]` | `(low, high)` | `group_ids` are task ids |
| `cohens_kappa` | `a: list[str]`, `b: list[str]` | `(float or None, ConfusionMatrix)` | none |
| `agreement_report` | `calibration: list[CalibrationItem]`, `judgements: list[Judgement]`, keyed on `response_id` | `AgreementReport` | none |
| `length_bias` | `lengths: list[float]`, `labels: list[str]`, `label_set: list[str]` | `dict[str, LengthBiasResult]` | none |
| `consistency_score` | `labels_by_task: dict[str, list[str or None]]` (task id to its k Sample labels) | `(float or None, int)` | the mapping keys |

`ScoredItem`, `RateResult`, `ConfusionMatrix`, `AgreementReport` and `LengthBiasResult` hold no model id, no Condition name and no sample index. `runs` chooses the inputs: for `length_bias` it passes the character lengths and Labels of the non-error Response and Judgement pairs of the Group, in the Group's fixed order. `consistency_score` returns `None` for the score when no task of the Group remains after error exclusion, in place of dividing by zero. An exported function that logs takes `log_ctx` and writes counts only (see "Analysis records" under shared.logging).

`bootstrap_ci`'s `group_ids` parameter makes task-level resampling for k samples (12.7) possible without a second function: resampling draws groups with replacement and includes every value of a drawn group, so all k samples of a task move together. An empty list raises `ValueError` (12.5). Before drawing resamples, `bootstrap_ci` and `rates_from_outcomes` put the groups in a canonical order (sorted by group id, then by value), so the order in which an app passes the items of a Group never changes a Rate or an interval (26.11).

`AgreementReport` holds `kappa`, `confusion_matrix`, `n`, `excluded_error_count`, `unmatched_calibration_ids: list[str]`, `unmatched_judgement_count: int`, `rankable: bool`, `warning: str | None`. The join (13.7, 13.11 to 13.14) is keyed on `response_id`. A repeated `response_id` among the judgements raises `ValueError` naming it (13.13). A repeated `response_id` in the calibration set was already rejected at load time by `tasksets.load_calibration_set` (13.10). `rankable` is false, with a warning, when kappa is below 0.6 or undefined (13.8).

`LengthBiasResult` holds `label`, `count`, `mean_length: float | None`, `r: float | None`, `flagged: bool`. `flagged` is computed once per call as `any(abs(r) > 0.3 for non-None r)` and stored identically on every result in the returned mapping, matching the single `flagged` semantics of 14.2 while keeping the per-label breakdown of 14.1. Undefined cases (zero members, all members, constant lengths, fewer than 2 items) return `None`, never NaN (14.3 to 14.5). The function takes plain numbers, not `Response` objects (14.10).

### runs

```python
# core/models.py
class Condition(BaseModel):
    name: str
    system_prompt_path: str | None   # None means "no system prompt"

class FakeProviderSettings(BaseModel):
    """The fake_provider block. Defaults follow requirement 15.16."""
    seed: int = 0
    failure_rate: float = 0.0               # validated in [0.0, 1.0]
    prices: dict[str, ModelPrice] = {}      # each price validated >= 0
    reports_cost: dict[str, bool] = {}      # every key must have an entry in prices

class RunConfig(BaseModel):
    taskset_path: str
    rubric_path: str
    candidate_model_ids: list[str]
    conditions: list[Condition]
    judge_model_id: str
    family_overrides: dict[str, str] = {}
    k: int = 3
    temperature: float = 0.7
    judge_temperature: float = 0.0
    max_tokens: int = 1024
    judge_max_tokens: int = 256
    max_concurrency: int = 8
    max_cost_usd: float
    dry_run_task_count: int | None = None
    seed: int = 0
    output_dir: str
    provider: Literal["openrouter", "fake"] = "openrouter"
    fake_provider: FakeProviderSettings | None = None   # required when provider == "fake", rejected when "openrouter"

class RunStatus(str, Enum):
    COMPLETED = "completed"
    STOPPED_COST_CAP = "stopped_cost_cap"
    REFUSED = "refused"

class CostEstimate(BaseModel):
    total_usd: float
    by_model: dict[str, float]      # candidates and the judge model
    calls_not_cached: int

class RunManifest(BaseModel):
    run_id: str
    created_at_utc: datetime
    git_commit: str
    status: RunStatus
    reason: str | None = None            # the Refusal_Reason; set only when status == REFUSED
    candidate_model_ids: list[str] = []
    judge_model_id: str | None = None
    returned_model_ids: dict[str, list[str]] = {}   # requested id -> distinct ids the API returned
    resolved_families: dict[str, str] = {}
    temperature: float | None = None
    max_tokens: int | None = None
    judge_temperature: float | None = None
    judge_max_tokens: int | None = None
    max_concurrency: int | None = None
    k: int | None = None
    taskset_hash: str | None = None
    rubric_hash: str | None = None
    cost_cap_usd: float
    cost_estimate_usd: float | None = None
    total_cost_usd: float = 0.0                 # sum of Actual_Spend over all calls
    calls_cost_reported: int = 0                # Actual_Spend taken from the Reported_Cost
    calls_cost_price_list: int = 0              # Actual_Spend from Price_List fallback
    calls_cached: int = 0                       # served from cache, zero spend
    calls_not_made: int = 0                     # paid (cache-miss) generation and judge calls not made because of the Cost_Cap, including a judge call whose Response was never generated; calls served from cache are never counted. status is stopped_cost_cap iff this is >= 1 (16.16)
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    latency_p50_by_model: dict[str, float] = {}  # non-error, non-cached Responses only
    latency_p95_by_model: dict[str, float] = {}
    dry_run: bool = False
    dry_run_task_count: int | None = None
    error_response_count: int = 0
    error_judgement_count: int = 0

class GroupTable(BaseModel):
    """Results for one Group (one Candidate_Model and one Condition), assembled by runs from analysis calls. Holds no Rate and no Bootstrap_Interval."""
    n: int                                 # Responses with no error and a non-error Judgement
    response_error_count: int              # Error_Record Responses (18.4)
    judgement_error_count: int             # error Judgements (18.4)
    consistency: float | None              # analysis.consistency_score; None when no task remains
    consistency_error_task_count: int      # tasks excluded because a Sample has an error Judgement
    length_bias: dict[str, LengthBiasResult]   # analysis.length_bias over non-error pairs, per Label

class UnitRecord(BaseModel):
    """Maps one Response_ID to the four values it was derived from, so a saved result can be regrouped."""
    response_id: str
    task_id: str
    candidate_model_id: str
    condition_name: str
    sample_index: int

class GroupItem(BaseModel):
    """One Sample of one Group as plain data. Holds no type owned by generation (26.3, 26.4)."""
    task_id: str
    task: Task                  # tasksets
    sample_index: int
    response_id: str
    response_length: int        # characters of the response text; 0 for an Error_Record
    response_is_error: bool
    judgement: Judgement        # judging; keeps its own error marker (26.5)

class GroupData(BaseModel):
    """All Samples of one (Candidate_Model, Condition) pair, in plain data."""
    candidate_model_id: str
    condition_name: str
    items: list[GroupItem]      # ordered by Task position in the Task_Set, then sample_index; empty when none

class RunResult(BaseModel):
    manifest: RunManifest
    responses: list[Response]
    judgements: list[Judgement]
    # What split_groups needs to regroup a saved run. A Response carries only its Response_ID, so these
    # fields record the run's own order and the Response_ID to identity mapping. Defaults let older files load.
    tasks: list[Task] = []               # the Tasks actually run (first N for a dry run), in Task_Set order
    candidate_model_ids: list[str] = []  # Run_Config order
    condition_names: list[str] = []      # Run_Config order
    units: list[UnitRecord] = []         # one per Response, in the fixed result order (18.12)
    # candidate model id -> condition name -> GroupTable (18.15). Nested mappings, not a joined
    # "model|condition" string, so ids and names containing any delimiter stay unambiguous.
    group_tables: dict[str, dict[str, GroupTable]] = {}
```

`GroupTable` is owned by `runs` and built from `analysis` result types. It holds no Response text and no Rate. A refused run has no `RunResult` and so no Group_Tables. The nested `group_tables` mapping replaces the earlier flat `error_counts` field: the per-Group error counts of 18.4 are `response_error_count` and `judgement_error_count`. The Run_Result stores the run's own order (`tasks`, `candidate_model_ids`, `condition_names`) and one `UnitRecord` per Response so that `split_groups` is a pure function of the Run_Result alone.

**Group_Data and `split_groups` (`core/groups.py`, 26.1 to 26.11).** `split_groups` is the one place where a flat Run_Result becomes per-Group plain data. It has two callers: `execute_run` (to build the Group_Tables) and the apps (to recompute rates).

```python
def split_groups(result: RunResult) -> list[GroupData]: ...
```

- **Order and completeness (26.2, 26.8).** It returns one `GroupData` for each pair in `result.candidate_model_ids` x `result.condition_names`, with the model as the outer loop and the Condition as the inner loop, so the list follows the Run_Config order. A pair with no Responses (every call was not made after a cost-cap stop) keeps an empty `items` list.
- **Items (26.3).** For each `UnitRecord` of the pair it joins the Response and the Judgement by `response_id` (unique and one-to-one, 18.14) and takes the Task from `result.tasks` by `task_id`. It sorts the items by Task position and then by `sample_index`, not by the position in `result.units`, so the output does not depend on how the input lists were ordered.
- **Errors (26.5).** An Error_Record Response gives an item with `response_is_error=True` and `response_length=0`. The Judgement is copied as it is, so its `error` marker stays and the item is excluded from rates and counted as an error by `analysis`.
- **No generation types (26.4).** `split_groups` reads `Response.text` and `Response.error` inside the function and stores only the length and the flag. A `GroupData` holds `Task` (tasksets), `Judgement` (judging) and plain `str`, `int` and `bool` values, so `analysis` never imports `generation`.
- **Purity (26.7).** No file, network or provider access, no logging of candidate values, no change to its argument. It returns new objects (`model_copy` of the Task and Judgement), so calling it twice returns equal lists.

**How a Group_Data maps onto the plain inputs of `analysis` (one Group per call).** Let `items = group.items` and `ok = [i for i in items if not i.response_is_error and i.judgement.error is None]`.

| `analysis` function | Plain input taken from the Group_Data |
| --- | --- |
| `score(tasks, judgements, scoring_fn)` | `[i.task for i in items]`, `[i.judgement for i in items]`, and the app's own `scoring_fn` |
| `rates_from_outcomes(scored)` | the `ScoredItem` list from `score`; it calls `bootstrap_ci` with the Task ids as `group_ids` |
| `bootstrap_ci(values, group_ids=...)` | for a custom statistic: per-sample values and `[i.task_id for i in items]` |
| `consistency_score(labels_by_task)` | `{task_id: [i.judgement.label or None for the Samples of that task]}` |
| `length_bias(lengths, labels, label_set)` | `[i.response_length for i in ok]`, `[i.judgement.label for i in ok]`, and the Rubric label names |

**How an app recomputes rates (26.9, 26.10).** The app loads a saved run with `load_run`, calls `split_groups(run)` once, and for each `GroupData` calls `analysis.score(tasks, judgements, my_scoring_fn)` and then `analysis.rates_from_outcomes(scored, seed=...)`. It keys the results itself by `candidate_model_id` and `condition_name`. The app makes no `Provider` and no `generate` or `judge` call, so the cost is zero and the Run_Result is unchanged. To try a second Scoring_Function, the app calls the same two functions again on the same `GroupData` list. Signatures used: `load_run(output_dir, run_id) -> RunResult`, `split_groups(RunResult) -> list[GroupData]`, `score(list[Task], list[Judgement], ScoringFunction) -> list[ScoredItem]`, `rates_from_outcomes(list[ScoredItem], *, seed) -> dict[Outcome, RateResult]`.

**Group_Tables (`core/grouping.py`, 18.15).** After the last call returns, and before the result is written, `runs` builds the Run_Result without tables, calls `split_groups` on it and then runs one pure step:

```python
def build_group_tables(
    groups: list[GroupData],
    rubric: Rubric,
    *, log_ctx: LogContext,    # run-level context: run_id, no response_id
) -> dict[str, dict[str, GroupTable]]: ...
```

For each `GroupData` it passes `analysis` only the plain lists of the table above:

1. Error counts: counted by `runs` from the `response_is_error` flags and the Judgement error markers. `n` is `len(ok)`.
2. `consistency_score` over `{task_id: [label or None per Sample]}`, where an error Judgement gives `None`.
3. `length_bias` over the lengths and Labels of the non-error pairs.

`runs` calls neither `score` nor `rates_from_outcomes`, so no Rate or Bootstrap_Interval enters a Group_Table (18.15, 20.15). A Group of the Run_Config with no item (every call of it was not made after a cost-cap stop) gets a `GroupTable` with zero counts, `consistency` `None` and the `length_bias` of empty data (count 0 and `r` `None` for every Label), so every Candidate_Model and Condition pair of the config has exactly one table in a displayable run. Because `split_groups` forms the Groups from the same ordered slots as the result lists (18.12), each Group_Table equals what `analysis` returns for that Group's data alone.

**RunConfig validation (requirements 15.2 to 15.16).** Field constraints are pydantic validators; each error names the field, and the model id where one applies.

- `max_concurrency`, `max_tokens`, `judge_max_tokens`: strict positive integers (`StrictInt`, so `true`, `2.5` and `"8"` are rejected). `temperature`, `judge_temperature`: numbers from 0.0 to 2.0 inclusive. `max_cost_usd`: greater than 0. Duplicate `candidate_model_ids` are rejected, as are duplicate condition names and family overrides that have an empty family or an id that is neither the judge nor a candidate.
- `provider` is `Literal["openrouter", "fake"]`, so any other value is rejected and the error names `provider` (15.12). It defaults to `openrouter`.
- A model validator on `RunConfig` cross-checks `provider` and `fake_provider`: `fake` without a `fake_provider` block is rejected, naming `fake_provider` (15.13); `openrouter` with a `fake_provider` block is rejected, naming `fake_provider` (15.14).
- `FakeProviderSettings` validators: `failure_rate` must be in [0.0, 1.0]; every price in `prices` must be a non-negative number; every model id in `reports_cost` must also be a key of `prices`. Each error names the field and the model id where one applies (15.15). When the block omits `seed`, `failure_rate`, `prices` or `reports_cost`, they default to 0, 0.0, `{}` and `{}` (15.16).

**FakeProvider construction (requirement 4.13).** `core/provider_factory.py` holds `build_provider(config) -> ModelProvider`. For `provider == "fake"` it returns `FakeProvider(seed=s.seed, failure_rate=s.failure_rate, prices=s.prices, reports_cost=s.reports_cost)` from `config.fake_provider`. For `"openrouter"` it returns `OpenRouterProvider()`. `generation` never imports `runs`, so the settings model stays in `runs` and is unpacked into plain keyword arguments. `execute_run` and `estimate_run` take the Price_List and the Reported_Cost from the provider built this way (16.10), so the cap logic is testable without the network.

A Refused_Manifest is a `RunManifest` with `status = REFUSED`, a `reason`, zero tokens, zero cost, empty latency maps, and every other field filled only if known at the point of refusal (19.8, 19.9). A run that is not refused has `reason = None` (19.12). No manifest field holds the API key (19.7).

```python
# __init__.py
__all__ = [
    "Condition", "RunConfig", "RunStatus", "CostEstimate", "RunManifest", "GroupTable", "RunResult",
    "UnitRecord", "GroupItem", "GroupData",
    "EstimateOutcome",
    "execute_run", "estimate_run", "load_run", "list_runs", "split_groups",
    "RunRefusedError", "RefusedRunLoadError", "RunNotFoundError",
]

def execute_run(
    config: RunConfig,
    *,
    provider: ModelProvider | None = None,
) -> RunResult:
    """Sync wrapper over one asyncio.run. Assigns the run_id and builds the LogContext first, so
    every record, including those of a refused run, carries it (22.8).
    It takes no Scoring_Function and computes no Rate. After the calls finish, it splits the results
    into Groups with split_groups and stores one GroupTable per Group (n, error counts, consistency,
    length bias) in RunResult.group_tables (18.15).
    Raises RunRefusedError after writing the Refused_Manifest."""

def estimate_run(config: RunConfig, *, provider: ModelProvider | None = None) -> EstimateOutcome:
    """Estimate_Only_Check. Runs every refusal check and computes the Cost_Estimate.
    Makes no completion call and writes no file."""

def load_run(output_dir: str | Path, run_id_or_path: str) -> RunResult: ...
def list_runs(output_dir: str | Path) -> list[RunManifest]: ...   # Displayable_Runs, top level only
def split_groups(result: RunResult) -> list[GroupData]: ...        # pure; one GroupData per (model, condition)
```

`provider` is an injection point for tests (for example the recording FakeProvider). When it is `None`, the provider is built from `config.provider`: `FakeProvider` from `config.fake_provider`, or `OpenRouterProvider`. `EstimateOutcome` is either `estimate: CostEstimate` with `cap_usd` and `would_be_refused=False`, or `would_be_refused=True` with the `reason` a real run would record. For an over-cap outcome, `estimate` is also filled in so the CLI can print it.

`RunRefusedError(reason, manifest, manifest_path)` and `RefusedRunLoadError(run_id, reason)` are typed errors. `RunNotFoundError(run_id)` is raised by `load_run` when neither a result nor a refused manifest exists.

**Pre-flight (`core/preflight.py`).** One function `preflight(config, provider) -> PreflightResult` evaluates the refusal conditions in this fixed order and stops at the first that applies. Both `estimate_run` and `execute_run` call it, so the two can never disagree:

1. `RunConfig` structurally invalid: raises the pydantic validation error naming the field. Because the run could not be formed, `execute_run` additionally refuses (and writes a Refused_Manifest) only when the output directory is readable (15.5). `estimate_run` raises the validation error and writes nothing (21.13).
2. `taskset_path` or `rubric_path` missing: refuse, reason names the path (15.6).
3. A condition's `system_prompt_path` is set but the file is missing or empty: refuse, reason names the path (7.5).
4. A model id has no resolvable family: refuse, reason names the id and states that a Family_Override is required (8.7).
5. The judge's Resolved_Family equals a candidate's: refuse, reason names the judge id, each conflicting candidate id and the shared family (8.9).
6. The Price_List (`await provider.price_list()`) has no prompt or completion price for the judge or a candidate: refuse, reason names the model (16.6). This check precedes the cap check because the estimate cannot be computed without prices.
7. `Cost_Estimate > max_cost_usd`: refuse, reason states the Cost_Estimate, the Cost_Cap and the per-model breakdown (16.5).

If none applies, `preflight` returns the `CostEstimate`. A dry run limits the Task_Set to its first N tasks before step 7 (17.2). `execute_run` writes the Refused_Manifest to `<output_dir>/refused/<run_id>.json`, creating the directory if needed, *before* making any paid call and before raising `RunRefusedError` (19.10, 19.11). If that write fails, it logs the failure and still raises with the reason (19.13). `estimate_run` never writes (19.14).

**Cost estimation (`core/cost.py`).**
```python
def estimate_cost(
    config: RunConfig, taskset: TaskSet, rubric: Rubric,
    prices: dict[str, ModelPrice], cache_dir: Path,
) -> CostEstimate: ...
```
For every generation call `(task, candidate, condition, sample)`, if `generation.is_cached(...)` returns `None`, charge `token_estimate(messages) * prompt_price + max_tokens * completion_price` of the candidate. For every judge call, charge the judge model `(token_estimate(judge_prompt_messages(task.prompt, "", rubric)) + max_tokens) * prompt_price + judge_max_tokens * completion_price`. The `+ max_tokens` term stands for the response text, which is unknown before generation and cannot exceed `max_tokens` tokens (16.12). A judge call is excluded only when its response is cached and `judging.is_cached`, called with a Judge_Input built from that cached response, reports a cached Judgement (16.13). Prices come from the Price_List only; no `reported_cost_usd` of any Response, cached or not, enters the estimate (16.3). The result is an upper bound for the calls that miss the cache (16.2).

**Actual spend and cost-cap algorithm (`SpendTracker` in `core/cost.py`).** The cap limits paid calls only (16.7, 16.8).
```python
def actual_spend(prompt_tokens: int, completion_tokens: int, reported_cost_usd: float | None,
                 cache_hit: bool, price: ModelPrice) -> tuple[float, str]:
    """Returns (usd, source) with source in {"reported", "price_list", "cache"}.
    Cache hit: 0.0. Reported_Cost present: that value. Otherwise price-list rate times actual tokens."""
```
`SpendTracker` holds an `asyncio.Lock`, the accumulated spend, the three source counters and `calls_not_made`. The cap check applies to paid calls only, so the wrapper first determines the cache status of the call through `generation.is_cached` or `judging.is_cached`, which are read-only and need no lock, and only then consults the tracker. Every call wrapper does:

1. **Classify.** Ask `is_cached` for this call. For a judge call, the Response must exist: a judge call whose Response was never generated (its generation was a paid call that was not made) cannot be classified as cached and counts as a paid call not made.
2. **Cached call.** Serve it through `generate` or `judge`, which returns the cached result. It adds zero spend, increments `calls_cached`, and never consults the Cost_Cap, so it is served even after the cap is reached (16.8, 16.13).
3. **Paid call.** Under the lock, if accumulated spend is at or above the Cost_Cap, increment `calls_not_made` and return without starting the call (16.8, 16.9). Otherwise acquire the semaphore and run the call.
4. **Account.** After a paid call finishes, under the lock add `actual_spend(...)` to the total and bump the matching source counter (16.4, 16.7).

If `generate` or `judge` returns a cache hit although `is_cached` said miss (another call wrote the same key in between), the result is counted as a cached call with zero spend, so the classification race can only make the estimate more conservative.

Paid calls already past step 3 (at most `max_concurrency` of them) finish and their spend is added, so the run ends with a spend of at most the Cost_Cap plus the cost of `max_concurrency` In_Flight paid calls (16.11); cached calls add nothing to that bound. Results of completed calls are kept and the manifest records the actual spend and `calls_not_made` (16.9).

**Status decision rule (16.16, 18.8).** After all coroutines finish, a run that is not refused gets `stopped_cost_cap` if and only if `calls_not_made >= 1`, and `completed` otherwise. Reaching the cap alone does not decide the status: a run in which the cap is reached but every remaining call is served from cache, or no call remains, is `completed` with `calls_not_made = 0`. The manifest `status`, `calls_not_made` and the file location (top level of `output_dir` for both statuses) follow from this one rule, and the CLI maps `stopped_cost_cap` to exit code 3.

**Concurrency (`core/concurrency.py`).** One `asyncio.Semaphore(max_concurrency)` is shared across generation and judge calls (18.10). Each `(task, candidate, condition, sample)` unit is a coroutine that acquires the semaphore for its generation call, releases it, then, if the Response was produced, acquires the semaphore again for its judge call. The two calls therefore interleave with other units instead of running in two waves, and the number of In_Flight_Calls never exceeds `max_concurrency`. Each call's retry and backoff runs inside its own slot, so one call's 429 delay never blocks another's (18.11).

**Result ordering (18.12).** `execute_run` pre-computes, from the Run_Config alone, the flat index of each `(task position, candidate position, condition position, sample index)` in that priority order. Coroutines write into their assigned slot, never append. After the run, slots of calls never made (cost-cap stop) are dropped, preserving relative order.

**Judge_Input construction and Mapping_Lines (`core/pipeline.py`).** After preflight passes, `execute_run` emits all Mapping_Lines (see "shared.logging") and then schedules the units. For each unit, once a Response exists, `runs` builds `JudgeInput(task_prompt=task.prompt, response_text=response.text, response_id=response.response_id, response_is_error=response.error is not None)` and calls `judging.is_cached` or `judging.judge` with it and the call-level context. The Judge_Input is the only way a Response reaches `judge`, so no Task `id`, Candidate_Model id, Condition name or sample index crosses the boundary (18.7). Preflight and `estimate_run` call the `is_cached` functions with the run-level context, so they emit no `response_id`.

**Result store (`core/result_store.py`).**
- The result file holds the whole `RunResult`, including `tasks`, `candidate_model_ids`, `condition_names`, `units` and `group_tables` (nested model id then Condition name, then `GroupTable`). `load_run` parses it with the same pydantic models, so the tables round-trip with the Responses and Judgements, and an invalid table is reported as an error naming the file and the failing field (20.5). A result file with no `group_tables` key loads with an empty mapping.
- `write_result(result, output_dir)` writes `<output_dir>/<run_id>.json` atomically (temp file then `os.replace`, 20.6) and only inside `output_dir` (20.7).
- `write_refused(manifest, output_dir)` writes `<output_dir>/refused/<run_id>.json` the same way.
- `list_runs(output_dir)` globs `output_dir/*.json` at the top level only (20.10, 20.11). Each file is parsed as a `RunResult`; an unreadable or invalid file is skipped with a warning naming the file (20.12). Only runs with status `completed` or `stopped_cost_cap` are returned. It never opens `refused/` or any other subfolder.
- `load_run(output_dir, run_id_or_path)`:
  - Given a file path, it parses the file. A file that parses as a `RunManifest` with status `refused` raises `RefusedRunLoadError(run_id, reason)` (20.8). Any other parse or schema failure raises an error naming the file and the failing field (20.5).
  - Given a run id, it looks for `<output_dir>/<run_id>.json` first and returns the `RunResult`. If absent, it looks for `<output_dir>/refused/<run_id>.json` solely to raise `RefusedRunLoadError` (20.13). If neither exists, it raises `RunNotFoundError(run_id)`.
  - It never returns a `RunResult` or a listing entry for a file inside `refused/` (20.14).

### CLI

```python
# runs/cli.py
def main(argv: list[str] | None = None) -> int: ...
```

Options: `--config <file>` (required), `--dry-run N`, `--estimate-only`. It is run as `python -m eval_skeleton.modules.runs.cli` with no `[project.scripts]` entry (25.3).

Exit codes:

| Code | Meaning |
|---|---|
| 0 | run `completed`, or `--estimate-only` within the cap with no other refusal condition |
| 1 | invalid config, missing config file, or other non-refusal error |
| 2 | refusal exit code: `RunRefusedError` in a real run, or `--estimate-only` where the run would be refused |
| 3 | run ended with `stopped_cost_cap` |
| 4 | `OPENROUTER_API_KEY` missing and the config does not select `FakeProvider` |

Behaviour:

- **No rates.** The CLI has no Scoring_Function and calls `execute_run` as it is, so the result file it writes holds the Responses, Judgements and Group_Tables (n, error counts, consistency, length bias) and no Rate and no Bootstrap_Interval (21.15). An app computes rates later from the saved run through `split_groups`.
- **Real run.** Calls `execute_run`. On `completed`, prints the run id, status, total cost, error counts and result file path, exits 0 (21.1). On `stopped_cost_cap`, prints the status and result path, exits 3 (21.6). On `RunRefusedError`, prints the Refusal_Reason and the Refused_Manifest path, prints no result file path, writes no Run_Result, and exits 2 (21.4, 21.8). An invalid config exits 1, or exits 2 when the config holds enough valid information to form a Refused_Manifest (21.5).
- **`--estimate-only`.** Calls `estimate_run` and never `execute_run`. Within the cap and with no other refusal condition, it prints the Cost_Estimate with the per-model breakdown and the Cost_Cap, writes nothing, and exits 0 (21.3, 21.10). Over the cap, it prints the Cost_Estimate, the Cost_Cap and a statement that the run would be refused, writes no manifest of any kind, and exits 2 (21.11). For any other refusal condition (family conflict, missing family, missing price, missing file, missing system prompt file) it prints the Refusal_Reason and the same statement, writes nothing, and exits 2 (21.12). An invalid config prints the validation error, writes nothing, and exits 1 (21.13).
- **`--dry-run N`** overrides `dry_run_task_count` of the config, in both modes, so `--estimate-only --dry-run N` estimates the first N tasks only (21.2, 21.14).
- **Key check.** If the config selects OpenRouter and `OPENROUTER_API_KEY` is absent, it prints a message naming the variable and exits 4 (21.7). A config that selects `FakeProvider` needs no key and no network (21.9).

## Data Models

Cross-module pydantic models and their owners:

| Type | Owning module | Consumers |
|---|---|---|
| `Task`, `TaskSet`, `Rubric`, `CalibrationItem` | tasksets | generation, judging, analysis, runs |
| `Response`, `ErrorDetail`, `GenerationParams`, `ModelPrice` | generation | judging, runs |
| `JudgeInput`, `Judgement` | judging | analysis, runs |
| `ScoredItem`, `RateResult`, `ConfusionMatrix`, `AgreementReport`, `LengthBiasResult` (none holds a model id or Condition name) | analysis | runs, apps |
| `Condition`, `RunConfig`, `RunStatus`, `CostEstimate`, `EstimateOutcome`, `RunManifest`, `GroupTable`, `UnitRecord`, `GroupItem`, `GroupData`, `RunResult` | runs | apps |

### Sequence: one real run

```mermaid
sequenceDiagram
    participant CLI
    participant Runs as runs.execute_run
    participant Tasksets
    participant Gen as generation
    participant Judge as judging
    participant Analysis as analysis
    participant Cache as .cache/*
    participant Provider
    participant Out as output_dir

    CLI->>Runs: execute_run(config)
    Runs->>Runs: assign run_id, create LogContext (before the first log record)
    Runs->>Tasksets: load_taskset / load_rubric
    Runs->>Provider: price_list()
    Runs->>Gen: is_cached(...) for each generation call (run-level context)
    Runs->>Judge: is_cached(...) for each judge call (run-level context)
    Runs->>Runs: preflight: files, family, prices, Cost_Estimate vs cap
    alt any refusal condition
        Runs->>Out: write refused/<run_id>.json (Refused_Manifest)
        Runs-->>CLI: raise RunRefusedError
    else proceed
        Runs->>Runs: emit one Mapping_Line per Response_ID (four candidate values, run_id, response_id)
        loop each task, candidate, condition, sample (bounded by semaphore)
            Runs->>Gen: is_cached(...) (call-level context, classify before consulting the tracker)
            alt call is cached
                Note over Runs,Gen: served, spend 0, never checked against the cap
            else call is paid
                Runs->>Runs: SpendTracker: spend >= cap? count call_not_made and skip
            end
            Runs->>Gen: generate(...) (only if served or paid and under cap)
            Gen->>Cache: lookup key
            alt cache hit
                Cache-->>Gen: cached Response (spend 0)
            else miss
                Gen->>Provider: complete(...)
                Provider-->>Gen: Response or Error_Record
                Gen->>Cache: atomic write (if not error)
            end
            Gen-->>Runs: Response
            Runs->>Runs: build Judge_Input (task prompt, response text, response_id, error flag)
            Runs->>Judge: is_cached(judge_input, rubric, ...) (same cached / paid split; a judge call whose Response was never generated counts as a paid call not made)
            Runs->>Judge: judge(judge_input, rubric, ...)
            Judge->>Cache: lookup key (miss: provider call, atomic write if not error)
            Judge-->>Runs: Judgement
            Runs->>Runs: add Actual_Spend (reported cost, else list price x tokens)
        end
        Runs->>Runs: status = stopped_cost_cap if calls_not_made >= 1, else completed
        Runs->>Runs: split_groups(result) gives one GroupData per (Candidate_Model, Condition)
        loop each GroupData
            Runs->>Analysis: consistency_score, length_bias (plain lists of this Group only)
            Analysis-->>Runs: results with no model id or Condition name
            Runs->>Runs: store GroupTable (n, error counts, consistency, length bias; no rates) under group_tables[model id][condition name]
        end
        Runs->>Out: write <run_id>.json (completed or stopped_cost_cap)
        Runs-->>CLI: RunResult
    end
```

### Sequence: Estimate_Only_Check

```mermaid
sequenceDiagram
    participant CLI
    participant Runs as runs.estimate_run
    participant Provider
    participant Cache as .cache/*

    CLI->>Runs: estimate_run(config)
    Runs->>Provider: price_list() (no completion call)
    Runs->>Cache: is_cached lookups (read only)
    Runs->>Runs: preflight and Cost_Estimate
    Runs-->>CLI: EstimateOutcome (estimate, cap, would_be_refused, reason)
    Note over CLI,Cache: No file is written: no Run_Manifest, no Refused_Manifest, no Run_Result
    Note over Runs: No LogContext is created, so estimate_run records carry no run_id
    CLI->>CLI: print; exit 0 within cap, exit 2 if the run would be refused
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system—essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Reflection on redundant properties

Before finalizing, several prework-identified properties were merged: the generation-cache key-sensitivity property subsumes the separate "cache hit avoids provider call" and "cache-hit indicator" checks; the judgement-cache property mirrors it, so it is stated once with the same shape; the consistency-score "all identical → 1.0" case (14.13) is folded into the general consistency-score property as an instance; the length-bias "flagged iff any |r|>0.3" property (14.2) stays separate from the affine-invariance property (14.8) because they test different transformations. On the cost side, the "estimate uses the Price_List only", "estimate excludes cached calls" and "estimate follows the token rule" criteria are combined into one estimate-formula property, while the Token_Estimate rounding rule keeps its own property because `FakeProvider` token accounting depends on it too. The "estimate is an upper bound" and "cap overshoot is bounded" properties stay separate: they hold in different regimes (run not stopped versus run stopped). Properties 42 (cached calls still served, paid calls not made) and 43 (status decision rule) are separate from 41 because they check which calls were made and the resulting status, not the spend bound. The provider-settings property (31) covers validation and FakeProvider construction together because construction is only defined for valid settings. The logging properties split by the claim they check: run_id coverage (49), the Mapping_Line join on response_id (50), no full text (51), the estimate-only negative case (52), the context object itself (53), identity independence of the judge (54) and candidate-free judging, analysis and HTTP logs (55). Property 54 covers the Judge_Input, prompt, cache key and Judgement; Property 20 covers key sensitivity, so neither subsumes the other. The grouping criteria give three properties: 56 (one Group_Table per Group, equal to analysis on that Group alone), 57 (the stored Run_Result and its JSON hold no rates) and 58 (analysis logs hold no candidate value, checked directly on the analysis functions, whereas Property 55 checks the logs of a whole run). The `split_groups` criteria give four more: 59 (partition, order and completeness), 60 (purity and idempotence, merged because both say the output is a function of the input alone), 61 (order independence of app-side analysis) and 62 (recomputing rates makes no paid call and leaves the run unchanged). The three Group_Table criteria for rates and the old property 57 about rates appearing only with a scoring function were removed because `runs` no longer receives a Scoring_Function. The criterion that no analysis signature carries a model id or Condition name (11.10, 24.38) quantifies over a fixed, finite set of exported functions, so it is a signature-inspection example test and not a property.

### Property 1: TaskSet round trip

For any valid `TaskSet`, serializing it to YAML, loading it back and serializing again produces an object equal to the first serialization's source.

**Validates: Requirements 1.6**

### Property 2: Task field validation

For any candidate task dictionary, `load_taskset` accepts it as a `Task` if and only if `id` and `prompt` are non-empty strings and `tags` is a list; otherwise it raises a validation error naming the failing field.

**Validates: Requirements 1.2**

### Property 3: Duplicate task id rejected

For any `TaskSet` containing two or more tasks sharing the same `id`, `load_taskset` raises a validation error whose message names that `id`.

**Validates: Requirements 1.3**

### Property 4: Rubric round trip

For any valid `Rubric`, serializing it to YAML, loading it back and serializing again produces an equivalent object.

**Validates: Requirements 2.7**

### Property 5: Rubric label and flag validation

For any candidate rubric dictionary, `load_rubric` accepts it only if it has at least two uniquely named labels with non-empty definitions and every flag (if any) has a unique name, a non-empty definition, and does not collide with a label name; otherwise it raises a validation error.

**Validates: Requirements 2.2, 2.3, 2.5**

### Property 6: Content hash is formatting-invariant and content-sensitive

For any two YAML documents that parse to the same `TaskSet` or `Rubric` object, their content hashes are equal; for any two that parse to different objects (differing in any task or rubric field), their content hashes differ.

**Validates: Requirements 3.2, 3.3**

### Property 7: FakeProvider determinism

For any seed, model id, message list, parameters and sample index, two calls to `FakeProvider.complete` with identical arguments return `Response` objects with identical `text`.

**Validates: Requirements 4.3**

### Property 8: FakeProvider token and length accounting

For any seed, model id, messages and `max_tokens`, the `Response` returned by `FakeProvider` has `text` of at most `4 * max_tokens` characters, `completion_tokens` at most `max_tokens`, `prompt_tokens` equal to the token estimate of the messages, and `completion_tokens` equal to the character length of `text` divided by 4 rounded up.

**Validates: Requirements 4.5, 4.9, 4.10**

### Property 9: FakeProvider failure determinism

For any seed, model id, messages, parameters and sample index, and for any order in which multiple such calls are issued, whether a given call fails under a configured `failure_rate` or scripted failure is the same regardless of call order or interleaving with other calls.

**Validates: Requirements 4.6**

### Property 10: FakeProvider price list and reported cost

For any `FakeProvider` configuration with a price table and a per-model cost-reporting switch, `price_list()` returns exactly the configured model ids and prices; and for any call, `reported_cost_usd` equals prompt tokens times the prompt price plus completion tokens times the completion price when the model is configured to report cost, and is absent when it is configured to report no cost.

**Validates: Requirements 4.11, 4.12**

### Property 11: Generation cache key sensitivity and hit behavior

For any two generation calls, if their model id, messages, temperature, `max_tokens` and sample index are all equal, the second call returns the first call's cached `Response` (with `cache_hit=True` and `response_id` rebound to the second call's own id) without invoking the provider, and `is_cached` returns that same Response; if any one of those five values differs, the two calls use different cache keys and the provider is invoked for both.

**Validates: Requirements 6.2, 6.3, 6.5, 6.7, 6.8, 6.10**

### Property 12: Error responses are never cached

For any generation call whose provider returns an `ErrorDetail`-bearing `Response`, repeating the identical call invokes the provider again rather than returning a cached result.

**Validates: Requirements 6.4**

### Property 13: Condition message construction

For any task and any condition, the message list sent to the provider is `[system message from the condition's file, user message with the task prompt]` when the condition names a system prompt file, and `[user message with the task prompt]` alone when the condition is "no system prompt".

**Validates: Requirements 7.3, 7.4**

### Property 14: Response id determinism and injectivity

For any two 4-tuples of (task id, candidate model id, condition name, sample index), `compute_response_id` returns equal ids if the tuples are equal and different ids if the tuples differ in any component, including tuples whose string components differ only in where a delimiter character falls.

**Validates: Requirements 7.7, 7.8**

### Property 15: Judge prompt depends on task prompt, response text and rubric only

For any Judge_Input and Rubric, the built judge prompt contains the rubric's labels, flags and judge instructions and the task prompt, never contains the Response_ID, and always contains the response text wrapped in intact, non-collided start/end delimiters even when the response text itself contains the literal delimiter string; and for any two Judge_Inputs that differ only in `response_id` or `response_is_error`, the built prompts are equal.

**Validates: Requirements 8.1, 8.2, 8.3, 8.4**

### Property 16: Family resolution and conflict detection

For any judge model id, list of candidate model ids and family-override mapping, `resolve_family` returns the override (case-insensitively) when one exists for a model id and otherwise the prefix before the first `/`, or no family when the id has no `/` and no override; and `families_conflict` reports a conflict if and only if the judge's resolved family equals, case-insensitively, the resolved family of at least one candidate.

**Validates: Requirements 8.5, 8.6, 8.7, 8.8, 8.9, 8.10**

### Property 17: Invalid judge output or an error flag becomes an error judgement

For any judge model reply that is not valid JSON, is valid JSON missing a required field, names a label outside the rubric's label set, names a flag outside the rubric's flag set, or has an empty `reason`, `judge()` returns a `Judgement` with `error` set and the raw reply preserved, rather than raising; and for any Judge_Input whose `response_is_error` is true, `judge()` returns a `Judgement` with `error` set and invokes the provider zero times.

**Validates: Requirements 9.2, 9.3, 9.4**

### Property 18: Fenced JSON extraction

For any valid judge JSON reply wrapped in a Markdown code fence with arbitrary leading/trailing whitespace and an optional language tag, `judge()` extracts and validates the JSON exactly as it would for an unfenced reply.

**Validates: Requirements 9.6**

### Property 19: Judgement response id binding

For any Judge_Input passed to `judge()`, whether the result is a successful `Judgement`, an error `Judgement` or a cache hit, its `response_id` equals the input's `response_id`.

**Validates: Requirements 9.7, 10.8**

### Property 20: Judgement cache key sensitivity

For any two judge calls, if their judge model id, built prompt (and so task prompt and response text), judge temperature, judge max tokens and rubric hash are all equal, then whatever their `response_id` values, the second call returns the first call's cached non-error `Judgement` (with `response_id` rebound and `cache_hit` true) without invoking the provider, and `is_cached` reports true for it; if any one of those values differs, the two calls use different cache keys; the key does not depend on `response_id`; and no error `Judgement` is ever written to the cache.

**Validates: Requirements 10.2, 10.3, 10.4, 10.5, 10.7, 10.10**

### Property 21: Scoring excludes errors and sums to one

For any list of (task, judgement) pairs, `score()` produces exactly one `ScoredItem` per pair, marking error judgements as excluded without calling the scoring function on them; the resulting rates over every distinct outcome present among non-error items sum to 1 within a tolerance of 1e-9; and reordering the input pairs before scoring does not change any rate.

**Validates: Requirements 11.3, 11.7, 11.8**

### Property 22: Bootstrap interval validity and determinism

For any non-empty list of values in [0, 1], `bootstrap_ci` returns a lower bound at most the point estimate, a point estimate at most the upper bound, and both bounds within [0, 1]; for a list of identical values, the lower and upper bounds are equal; and calling `bootstrap_ci` twice with identical inputs (including the fixed seed) returns identical intervals.

**Validates: Requirements 12.2, 12.3, 12.4**

### Property 23: Model comparison follows interval overlap

For any two bootstrap intervals, comparing the two rates reports "different" exactly when the intervals do not overlap, and "no clear difference on this set" otherwise.

**Validates: Requirements 12.6**

### Property 24: Task-grouped resampling keeps samples together

For any set of tasks each with k per-task values and group ids set to the task id, every resample drawn by `bootstrap_ci` includes either all k values of a task or none of them.

**Validates: Requirements 12.7**

### Property 25: Cohen's kappa bounds and symmetry

For any two equal-length label sequences, `cohens_kappa` returns a value within [-1, 1] and a confusion matrix whose entries sum to the sequence length; for two identical sequences containing at least two distinct labels, kappa equals 1.0; and swapping the two input sequences returns the same kappa and the transposed confusion matrix.

**Validates: Requirements 13.2, 13.3, 13.4**

### Property 26: Agreement report join is order-independent and exhaustive

For any calibration set and any list of judgements, reordering either input does not change the reported kappa, confusion matrix, matched count, or unmatched counts; and the matched count plus the excluded-error count plus the count of calibration items with no matching judgement equals the total number of calibration items.

**Validates: Requirements 13.11, 13.12, 13.14**

### Property 27: Length bias correlation bounds and flag logic

For any response-length list and label list over a fixed label set, every non-`None` per-label correlation has absolute value at most 1 within a tolerance of 1e-9, and `flagged` is true if and only if some label's correlation has absolute value greater than 0.3.

**Validates: Requirements 14.2, 14.7**

### Property 28: Length bias is affine-invariant and order-independent

For any response-length list, label list and label set, and for any scale factor a > 0 and offset b, replacing every length L with a·L + b leaves every correlation unchanged within a tolerance of 1e-9 and leaves which correlations are `None` unchanged; and reordering the items leaves every correlation, every mean length and `flagged` unchanged.

**Validates: Requirements 14.8, 14.9**

### Property 29: Consistency score matches exact agreement fraction

For any mapping from task id to its k sample labels, `consistency_score` excludes from the denominator and counts as an error any task with at least one error-marked sample, and otherwise returns the exact fraction of remaining tasks whose k labels are all identical — in particular 1.0 when every task's samples are identical.

**Validates: Requirements 14.11, 14.12, 14.13**

### Property 30: RunConfig numeric validation

For any candidate Run_Config values, loading accepts `max_concurrency`, `max_tokens` and `judge_max_tokens` only when each is an integer greater than 0 (a boolean, a non-integer number or a string is rejected), accepts `temperature` and `judge_temperature` only when each is a number from 0.0 to 2.0 inclusive, accepts `max_cost_usd` only when positive, and rejects duplicate Candidate_Model ids; each rejection names the field or model id; omitted fields take the documented defaults.

**Validates: Requirements 15.2, 15.3, 15.8, 15.9, 15.10, 15.11**

### Property 31: Provider settings validation and FakeProvider construction

For any candidate Run_Config provider values, loading rejects a `provider` other than `openrouter` or `fake` (naming `provider`), rejects `fake` without a `fake_provider` block and `openrouter` with one (naming `fake_provider`), and rejects a `failure_rate` outside 0.0 to 1.0, a negative price and a `reports_cost` model id without a price (naming the field and the model id where one applies); an omitted `provider` is `openrouter`, and omitted block fields default to 0, 0.0, `{}` and `{}`; and for any valid `fake` configuration, the provider built by the Runs_Module has the configured seed and failure rate, a `price_list()` equal to the configured prices, and reports cost exactly for the models whose `reports_cost` entry is true.

**Validates: Requirements 4.13, 15.2, 15.12, 15.13, 15.14, 15.15, 15.16**

### Property 32: Response id uniqueness and one-to-one correspondence within a run

For any run with status `completed`, every response id among its responses is unique, and every response id corresponds to the response id of exactly one judgement.

**Validates: Requirements 18.14**

### Property 33: Run determinism with FakeProvider

For any `RunConfig` executed twice with `FakeProvider`, the same seed and an empty cache before each run, the two `RunResult`s are equal apart from run id, timestamp and latency values.

**Validates: Requirements 18.5**

### Property 34: Cache reuse makes reruns free

For any `RunConfig` executed once to populate the cache and then executed again unchanged, the second execution makes no provider completion calls.

**Validates: Requirements 18.6**

### Property 35: Result ordering is independent of completion order and concurrency

For any `RunConfig` whose generation and judge calls each resolve to a distinct cache key, executing it with `FakeProvider` under different `max_concurrency` values produces `RunResult`s that are equal apart from run id, timestamp, latency values and the recorded `max_concurrency`; within any one run, responses and judgements are ordered by task position, then candidate position, then condition position, then sample index, regardless of the order calls actually complete in.

**Validates: Requirements 18.12, 18.13**

### Property 36: In-flight calls never exceed max_concurrency

For any `max_concurrency` from 1 to 32 and any small `RunConfig` executed with a `FakeProvider` that records simultaneous calls, the peak number of simultaneous generation and judge calls together never exceeds `max_concurrency`.

**Validates: Requirements 18.10**

### Property 37: Token estimate rounds characters over four upward

For any list of messages, `token_estimate` equals the total number of characters of all message contents divided by 4, rounded up to the next integer, including when the character count is not divisible by 4.

**Validates: Requirements 16.2, 4.10**

### Property 38: Cost estimate follows the Price_List and excludes cached calls

For any `RunConfig`, Price_List and cache state, `estimate_cost` equals the sum, over exactly the generation calls and judge calls not served from cache, of the call's prompt Token_Estimate times the model's Price_List prompt price plus the call's completion allowance (`max_tokens` or `judge_max_tokens`) times the model's Price_List completion price, with the judge prompt Token_Estimate taken from the judge prompt built with an empty response plus `max_tokens`; and the estimate is unchanged by any `reported_cost_usd` values stored on cached Responses.

**Validates: Requirements 16.1, 16.2, 16.3, 16.12, 16.13**

### Property 39: Actual spend source and cache rule

For any completed call, its Actual_Spend equals zero when served from cache, otherwise equals the Reported_Cost when the provider reported one, otherwise equals the Price_List prompt price times the actual prompt tokens plus the Price_List completion price times the actual completion tokens; and the manifest total cost equals the sum of those values, with the three source counters summing to the number of calls made or cached.

**Validates: Requirements 16.4, 16.7, 19.3**

### Property 40: Cost estimate is a true upper bound

For any `RunConfig` executed with `FakeProvider`, over an empty cache and over a populated cache, with the provider reporting cost and with it reporting no cost, the accumulated Actual_Spend of a run that is not stopped by the Cost_Cap is at most the Cost_Estimate computed before the run.

**Validates: Requirements 16.14**

### Property 41: Cost cap overshoot is bounded

For any `RunConfig` executed with `FakeProvider`, over an empty or populated cache, the actual spend recorded in the manifest is at most the Cost_Cap plus the cost of `max_concurrency` In_Flight paid calls; and no paid call was started after accumulated spend reached the cap.

**Validates: Requirements 16.8, 16.11**

### Property 42: Cap reached serves cached calls and stops paid calls

For any `RunConfig` executed with `FakeProvider` over a partially populated cache and a Cost_Cap that is reached during the run, every call whose cache entry exists is served with `cache_hit` true and adds zero spend, every paid call that would start after the cap is reached is not made, and `calls_not_made` equals the number of such paid calls, counting a judge call whose Response was never generated; and, as the mirror case, when the cap is reached but every remaining call is served from cache, all of those calls are served and `calls_not_made` is 0.

**Validates: Requirements 16.7, 16.8, 16.9, 16.13, 24.29**

### Property 43: Status follows the paid-calls-not-made rule

For any `RunConfig` executed with `FakeProvider` that is not refused, the Run_Status is `stopped_cost_cap` if and only if `calls_not_made` is at least 1, and is `completed` otherwise, including when the cap was reached but no paid call was left unmade; and the Run_Result file is written at the top level of `output_dir` in both cases.

**Validates: Requirements 16.16, 18.8, 19.3, 20.1**

### Property 44: Estimate-only check writes nothing and calls no provider

For any `RunConfig`, whether its estimate is within the cap, above the cap or blocked by another refusal condition, `estimate_run` returns an outcome that reports the estimate or the reason a real run would record, makes no completion call, and leaves the output directory and its Refused_Directory unchanged.

**Validates: Requirements 16.15, 19.14, 21.3**

### Property 45: Refusal writes a Refused_Manifest and nothing else

For any `RunConfig` that meets a refusal condition (family conflict, missing family, estimate above the cap, missing price, missing file, missing system prompt file), `execute_run` raises `RunRefusedError` holding the reason, makes no completion call, writes exactly one file at `<output_dir>/refused/<run_id>.json` holding a manifest with status `refused`, a non-empty reason, zero tokens and zero cost, and writes no file at the top level of `output_dir`.

**Validates: Requirements 7.5, 8.9, 16.5, 16.6, 18.9, 19.8, 19.9, 19.10, 19.11**

### Property 46: Dry run selects a deterministic prefix

For any task set and any requested dry-run count N, a dry run executes exactly the first `min(N, number of tasks)` tasks in task-set file order, and the manifest records that actual count.

**Validates: Requirements 17.1, 17.5**

### Property 47: Result file round trip

For any valid `RunResult`, serializing it to JSON, loading it with `load_run` and serializing again produces an equivalent object.

**Validates: Requirements 20.4**

### Property 48: Refused runs are invisible to listing and loading

For any output directory containing a mix of completed, cost-cap-stopped and refused runs, with a refused run's files only under `refused/`, `list_runs` returns exactly the completed and cost-cap-stopped ones, even when a Run_Result file is also placed inside `refused/`; and `load_run` raises `RefusedRunLoadError` for every refused run's id and file path while returning a `RunResult` for every other run.

**Validates: Requirements 20.8, 20.10, 20.11, 20.13, 20.14**

### Property 49: Every record of a run carries its run_id

For any small `RunConfig` executed with `FakeProvider` with `max_concurrency` from 1 to 32, including configs that complete, stop at the Cost_Cap or are refused, every log record emitted by an `eval_skeleton.*` logger during `execute_run`, including records from the generation, judging, analysis and runs modules and `shared.http`, has a `run_id` attribute equal to the `run_id` of the Run_Manifest, which for a refused run is the `run_id` of its Refused_Manifest.

**Validates: Requirements 22.7, 22.8**

### Property 50: One Mapping_Line per Response_ID and logs join on response_id

For any small `RunConfig` executed with `FakeProvider` with `max_concurrency` from 1 to 32, over an empty or populated cache and with or without a Cost_Cap stop, the run emits exactly one Mapping_Line for each Response_ID of its unit table, including units served from cache, units that ended in an Error_Record and Paid_Calls not made; the Task `id`, Candidate_Model id, Condition name and sample index of each Mapping_Line give its `response_id` through `compute_response_id`; each Mapping_Line precedes every other record with that `response_id`; every record with a `response_id` attribute has a Mapping_Line with the same `response_id` and `run_id`; every Response_ID of the Run_Result occurs on at least one record; and for a refused run no record has a `response_id` attribute and no Mapping_Line exists.

**Validates: Requirements 22.9, 22.10, 22.12, 22.14, 22.15**

### Property 51: Logs never contain full text

For any task prompts, system prompt, Response texts and raw judge outputs of random content, no log record message or `extra` value emitted during `execute_run` contains the full text of any of them; at most their character count appears.

**Validates: Requirements 22.13**

### Property 52: Estimate-only records carry no run_id

For any `RunConfig`, every log record emitted by an `eval_skeleton.*` logger during `estimate_run` has no `run_id` attribute and no `response_id` attribute.

**Validates: Requirements 22.7, 22.10**

### Property 53: Binding a call context never changes its parent

For any `LogContext` and any sequence of `for_call` bindings with arbitrary Response_IDs, the parent's `run_id`, `response_id` and `extra()` are unchanged, the `extra()` of each child holds exactly that child's `response_id` and the parent's `run_id` and no other key, and the `extra()` of a context with no `response_id` has no `response_id` key.

**Validates: Requirements 22.9, 22.11, 22.12**

### Property 54: Candidate identity never reaches the judge

For any small `RunConfig` executed with `FakeProvider` with distinctive task ids, model ids and condition names, no message sent to the Judge_Model and no field of any `Judgement` contains a Task `id`, Candidate_Model id or Condition name of its unit; and for any two units whose task prompts and response texts are equal but whose Candidate_Identities differ (using a FakeProvider that returns the same text for every candidate), the two Judge_Inputs differ only in `response_id`, the judge prompts are equal, the judgement cache keys are equal, and the Judgements are equal apart from `response_id`.

**Validates: Requirements 8.3, 10.2, 18.7, 22.17**

### Property 55: Judging, analysis and HTTP logs are free of candidate values

For any small `RunConfig` executed with `FakeProvider` with `max_concurrency` from 1 to 32 and distinctive task ids, model ids and condition names, every record emitted by the `eval_skeleton.judging` logger has a `run_id` attribute and a `response_id` attribute that occurs in the Run_Result, and no `extra` key besides these two; every record emitted by the `eval_skeleton.analysis` logger has a `run_id` attribute and no other `extra` key; and no record emitted by the judging, analysis or `shared.http` loggers contains a Task `id`, Candidate_Model id, Condition name or sample index in its message or in any `extra` value, or an `extra` key named `task_id`, `candidate_model_id`, `condition` or `sample_index`.

**Validates: Requirements 11.11, 22.9, 22.15, 22.16**

### Property 56: One Group_Table per Group, each equal to analysis on that Group alone

For any small `RunConfig` executed with `FakeProvider` with a run status `completed` or `stopped_cost_cap`, the Run_Result holds exactly one Group_Table for each pair of a Candidate_Model id and a Condition name of the config, keyed by that id and name; and each Group_Table's `n`, error counts, consistency and length bias equal what the Analysis_Module returns when called on the plain data of that Group alone, so removing or changing the data of any other Group leaves the table unchanged.

**Validates: Requirements 11.10, 18.4, 18.15**

### Property 57: The stored result holds no rates

For any small `RunConfig` executed with `FakeProvider`, whatever the run status, every Group_Table of the Run_Result has exactly the fields `n`, `response_error_count`, `judgement_error_count`, `consistency`, `consistency_error_task_count` and `length_bias`, and the JSON text of the result file written to the output directory contains no `rates`, `ci_low` or `ci_high` key and no Rate or Bootstrap_Interval value under any key.

**Validates: Requirements 18.15, 20.15, 21.15, 24.39**

### Property 58: Analysis functions neither take nor log candidate values

For any inputs to any function exported by the Analysis_Module, with distinctive Task `id` values, every log record that the Analysis_Module emits has a message and `extra` fields that contain no Task `id`, Candidate_Model id, Condition name or sample index and holds at most the key `run_id`; and the exceptions that the Analysis_Module raises are the only place a Task `id` can appear (`ScoringError`).

**Validates: Requirements 11.11, 22.16, 24.38**

### Property 59: split_groups partitions the Run_Result in the run's order

For any Run_Result, including one with dropped units (a cost-cap stop), error Responses, error Judgements and model ids or Condition names that contain `/` or `|`, `split_groups` returns exactly one Group_Data for each pair of `candidate_model_ids` and `condition_names`, in model-major then Condition order, with empty `items` for a pair without Responses; every Response_ID of the Run_Result occurs in exactly one Group_Item of exactly one Group_Data; the items of each Group_Data are ordered by Task position and then sample index; each Group_Item for an Error_Record Response has `response_is_error` true and `response_length` 0; each item whose Judgement has an error keeps that error marker; and no Group_Data or Group_Item holds an instance of a type owned by the Generation_Module.

**Validates: Requirements 26.2, 26.3, 26.4, 26.5, 26.6, 26.8**

### Property 60: split_groups is pure and idempotent

For any Run_Result, calling `split_groups` twice returns equal lists, the Run_Result is equal to a deep copy taken before the calls, and the result is the same when the Run_Result's `responses`, `judgements` and `units` lists are put in a different order.

**Validates: Requirements 26.7**

### Property 61: App-side analysis over groups is order independent

For any Run_Result, any pure Scoring_Function and any reordering of the list of Group_Data and of the Group_Items inside each Group_Data, applying `score` and `rates_from_outcomes` to each reordered Group_Data gives, for each pair of Candidate_Model id and Condition name, the same Rates (numerator, n, error count and Bootstrap_Interval) as for the original order.

**Validates: Requirements 26.11, 12.2**

### Property 62: Recomputing rates needs no paid call and leaves the run unchanged

For any small `RunConfig` executed with `FakeProvider` and any two pure Scoring_Functions, calling `split_groups` on the Run_Result and then `score` and `rates_from_outcomes` for every Group_Data with each Scoring_Function leaves the provider's call counter, the Run_Result and the files of the output directory unchanged, and gives for each Scoring_Function the same Rates as computing them on the Group's own data a second time.

**Validates: Requirements 26.9, 26.10, 24.40**

## Error Handling

- **Never raise across a provider boundary.** `ModelProvider.complete` always returns a `Response`; failures become `Response(error=ErrorDetail(...))`, never an exception, so `generate()` and `judge()` never catch provider exceptions (5.4, 9.5). `price_list()` on `OpenRouterProvider` is the one provider call that can fail for the whole run: if the models endpoint cannot be read after retries, preflight treats every model as having no price and refuses with a reason that names the first model and states the models endpoint failure.
- **Validation errors raise typed exceptions** (`TasksetValidationError`, `RubricValidationError`, pydantic's `ValidationError` for `RunConfig`) that name the offending field, caught at the CLI boundary and turned into exit code 1 plus a printed message.
- **Refusal is a return value inside the pipeline.** `preflight` returns a refusal; `execute_run` writes the Refused_Manifest into `<output_dir>/refused/` and *then* raises `RunRefusedError(reason, manifest, manifest_path)`, so the manifest write always precedes the exception (19.10). If the write fails, the failure is logged and the exception is still raised with the reason (19.13). `estimate_run` returns the same refusal as data and writes nothing.
- **Cost-cap stop is not an error.** It is a normal `RunStatus.STOPPED_COST_CAP` completion with partial results written to the top level of `output_dir`, not an exception.
- **Load errors.** `load_run` raises `RefusedRunLoadError` for a refused run, `RunNotFoundError` for an unknown run id, and an error naming the file and failing field for invalid JSON or schema violations. `list_runs` skips unreadable files with a warning naming the file.
- **Cache corruption** (unparseable file) is caught, logged at `WARNING` through the `eval_skeleton.generation` / `eval_skeleton.judging` loggers, and treated as a miss.
- **Secrets never appear in errors, logs, manifests, caches or results.** `OpenRouterConfigError` and all logged messages reference the *name* `OPENROUTER_API_KEY`, never its value.

## Testing Strategy

### Dual approach

Unit/example tests cover specific scenarios, schema edge cases and the CLI's exit-code paths (finite spaces not helped by iteration count). Property tests (Hypothesis) cover the 62 properties above, each run at a minimum of 100 iterations and tagged in its test body with a comment:

```python
# Feature: eval-skeleton-template, Property 14: Response id determinism and injectivity
```

Each correctness property is implemented by a single Hypothesis test.

### FakeProvider as the test backbone

All property and pipeline tests run against `FakeProvider`; `OpenRouterProvider` is tested separately with `httpx`'s `MockTransport` (no network) for its retry/backoff/timeout/4xx behavior and for `price_list()` parsing (Requirement 5). That is network-boundary behavior rather than a pure-function property, so it gets a handful of representative-case tests, not 100-iteration PBT. No test makes a network call (24.8).

### Hypothesis strategies (sketch)

- `tasks()`: builds `Task` with random non-empty `id`/`prompt` strings (including unicode and whitespace-only variants to exercise rejection paths) and random `tags` lists.
- `rubrics()`: builds label/flag dicts with controlled name collisions injected some fraction of the time, to hit both the accept and reject branches of Property 5.
- `response_id_tuples()`: generates `(task_id, candidate_id, condition_name, sample_index)` 4-tuples, including pairs that differ only by moving a `/` or `,` character between adjacent string fields, for Property 14.
- `judge_replies()`: valid JSON, JSON with a field removed, JSON with an out-of-rubric label, JSON wrapped in a fenced block with random surrounding whitespace, for Properties 17 and 18.
- `rate_lists()` / `kappa_sequences()` / `length_label_pairs()`: numeric/categorical generators bounded to realistic sizes (max ~200 items).
- `price_tables()`: per-model prompt and completion prices, with some models configured to report cost and some not, for Properties 10, 38, 39 and 40.
- `message_lists()`: message contents with character counts that are and are not divisible by 4, for Property 37.
- `run_configs_small()`: a constrained `RunConfig` generator (1-3 candidates, 1-2 conditions, k in 1-3, 2-6 tasks, `max_concurrency` 1 to 32) with `provider: "fake"`, used for Properties 32 to 36, 38 to 52 and 54 to 57 and 62 (properties 49 to 52 and 55 capture log records with `caplog`; property 62 also draws two pure functions from `scoring_functions()`). These run a full FakeProvider pipeline per iteration, so each example stays small and uses a temporary directory for `.cache/` and `output_dir`.
- `refusable_configs()`: starts from a valid config and applies one mutation (same-family judge, id without slash and no override, missing price, tiny cap, missing task set, empty system prompt file), for Properties 44, 45, 49 and 50.
- `partially_cached_capped_configs()`: a `run_configs_small()` config plus a pre-populated cache for a random subset of its calls and a cap sized to be reached part way through, for Properties 41 to 43.
- `provider_settings()`: valid and invalid `provider` and `fake_provider` combinations (unknown provider, missing or extra block, `failure_rate` out of range, negative price, `reports_cost` id without a price), for Property 31.
- `log_contexts()`: random `run_id` and `response_id` strings, including quotes, commas and slashes, for Property 53.
- `judge_inputs()`: `JudgeInput` values with random task prompt, response text (some containing the closing delimiter), response id and error flag, for Properties 15, 17, 19 and 20.
- `analysis_group_inputs()`: plain lists for one Group (tasks with distinctive ids, judgements including error ones, lengths, labels, calibration items) for Property 58 and the per-function analysis tests.
- `identity_pairs()`: two units with equal task prompt and response text and different task ids, model ids, condition names and sample indexes, for Property 54.
- `texts_with_marker()`: long prompt, system prompt, response and raw judge output strings that contain a distinctive marker, so the "no full text" check (Property 51) cannot pass by coincidence.

- `run_results()`: builds a `RunResult` directly, without running the pipeline, for Properties 59 to 61. It draws 1 to 3 model ids and 1 to 3 Condition names (some containing `/` and `|`), 1 to 5 Tasks, k from 1 to 3, a random subset of units to drop (a cost-cap stop, which leaves some pairs empty), Responses of random text with some Error_Records, and Judgements with labels from a small rubric and some error Judgements. Response_IDs come from `compute_response_id`, so the join is exact. It also returns shuffled copies of `responses`, `judgements` and `units` for Property 60.
- `scoring_functions()`: pure `(Task, Judgement) -> Outcome` functions over `Judgement.label` and flags, with at least two that differ on some label, for Properties 61 and 62.
- `reorderings()`: permutations of the list of Group_Data and of the Group_Items of each Group_Data, for Property 61.

### Fixtures

`src/eval_skeleton/modules/runs/tests/fixtures/`: `tasks.yaml` (≥4 tasks), `rubric.yaml` (≥3 labels, ≥1 flag), `system_prompt.txt`, `run_config.yaml` (2 candidates, 2 conditions, k=3, candidate and judge ids from different families, `provider: fake`, and a `fake_provider` block with `seed`, `failure_rate: 0.0`, `prices` for the judge and both candidates, and `reports_cost` set true for one candidate and absent for the other, so both Actual_Spend paths run) (Requirement 24.1). `src/eval_skeleton/modules/analysis/tests/fixtures/calibration.jsonl` (≥8 items, response ids matching the example run's outputs plus one that matches none), used by the `agreement_report` tests (Requirement 24.2).

### Example and integration tests by area

- **End to end (24.3 to 24.6).** The CLI runs with `FakeProvider` against the example files in a temporary directory with two candidates, two conditions and k=3, and the written results JSON is checked. Mirror cases: judge agreement and disagreement with the calibration set; Cost_Estimate below and above the Cost_Cap.
- **Family check (24.9, 24.10).** Cases: no slash and no override; override on the judge; override on a candidate; case-different match; same-family refusal; different-family acceptance. A family refusal writes a Refused_Manifest with `status` `refused`, a reason naming the judge id and shared family, and no Run_Result, Responses or Judgements.
- **Cost-cap refusal and cap stop (24.11, 24.17).** The over-cap refusal writes a Refused_Manifest stating the estimate and cap and makes no provider call. A recording FakeProvider asserts the peak simultaneous calls never exceeds `max_concurrency`. A cap stop with `max_concurrency` above 1 lets in-flight calls finish, starts no new Paid_Call, records the number of Paid_Calls not made, sets the Run_Status to `stopped_cost_cap`, and keeps spend within the bound of 16.11 (24.17).
- **Cap with a populated cache (24.29).** With a partially populated cache and a cap reached during the run: a call served from cache is still served after the cap is reached; a paid call that would start after the cap is not made; the status is `stopped_cost_cap` and the manifest records `calls_not_made`, counting a judge call whose Response was never generated. Mirror case: the cap is reached but every remaining call is cached, so the status is `completed` and `calls_not_made` is 0. Properties 42 and 43 cover the same behavior over generated configs.
- **Cost mechanics (24.22, 24.25, 24.26).** Defaults and recorded judge parameters; changing `judge_temperature`, `judge_max_tokens` or `max_tokens` changes the matching cache key; `max_tokens` is passed to the provider and recorded; the estimate follows the Token_Estimate rule with a case where the character count is not divisible by 4; the estimate uses the Price_List only and is unchanged by a populated cache of Responses that carry a Reported_Cost; cached calls are excluded from the estimate and add zero Actual_Spend; Actual_Spend uses the Reported_Cost when the FakeProvider reports cost and the Price_List times actual tokens when it reports none (mirror case); a model without a price refuses the run with a Refused_Manifest in `refused/` naming the model. Property 40 covers an empty and a populated cache.
- **Refusal storage and loading (24.12, 24.13, 24.27).** `load_run` raises `RefusedRunLoadError` for the run id (found in `refused/`) and for the file path of a refused run, raises `RunNotFoundError` for an unknown id, and returns a `RunResult` for a completed run. `list_runs` returns completed and `stopped_cost_cap` runs at the top level, omits refused runs, does not list a Run_Result file placed inside `refused/`, and the Refused_Manifest stays on disk. A Refused_Manifest is written into `refused/` and never at the top level of `output_dir`.
- **CLI (24.14, 24.23, 24.24).** A refused real run prints the Refusal_Reason, exits with code 2, writes the Refused_Manifest into `refused/`, writes no Run_Result, and the refusal exit code differs from the `stopped_cost_cap` code 3. `--estimate-only` above the cap prints the estimate, the cap and the "would be refused" statement, exits 2, makes no provider completion call, and leaves the output directory and `refused/` without any new file. The mirror case within the cap prints the estimate and cap, exits 0, makes no provider call and writes no file. `--estimate-only` with a same-family judge prints the Refusal_Reason, exits 2 and writes no file.
- **`execute_run` refusal (24.15).** `execute_run` raises `RunRefusedError` that holds the Refusal_Reason after a refusal.
- **Concurrency (24.16).** A Hypothesis test over `max_concurrency` 1 to 32 checks 18.13, and an example test runs the example Run_Config with `max_concurrency` 1, 2 and 8 and compares the Run_Results.
- **Config validation (24.18).** Defaults apply; `max_concurrency` values 0, -1, 2.5, `true` and "8" are rejected; a valid value is accepted (mirror case); invalid `max_tokens`, `judge_max_tokens`, `temperature` and `judge_temperature` are rejected.
- **Provider settings (24.28).** A `provider` with an unknown value is rejected naming `provider`; `fake` without a `fake_provider` block is rejected; `openrouter` with a `fake_provider` block is rejected; a `failure_rate` outside 0.0 to 1.0, a negative price and a `reports_cost` id without a price are rejected; and, as the mirror case, a valid `fake` config with a block is accepted and `build_provider` returns a FakeProvider with the given seed, failure rate, prices and reported-cost settings. Defaults (`provider` is `openrouter`, block fields 0, 0.0, `{}`, `{}`) are asserted. Property 31 covers the same space.
- **Logging (24.30 to 24.36).** All use `caplog` on the example pipeline with `FakeProvider`, in `runs/tests/test_logging.py`. The fixtures use distinctive task ids, model ids and condition names, so no string occurs by chance. (24.30) Every `eval_skeleton.*` record during `execute_run` has a `run_id` equal to the Run_Manifest's, from generation, judging, analysis, runs and `shared.http` (a `FakeProvider` configured with failures drives the `http`-path records through a scripted retry). (24.31) Every record emitted by `eval_skeleton.judging` has a `run_id`, a `response_id` that occurs in the Run_Result, no other `extra` key, and a message with none of the example run's task ids, candidate model ids, condition names and sample index. (24.32) A same-family refusal emits only records with the Refused_Manifest's `run_id`, none with a `response_id` and no Mapping_Line; a `stopped_cost_cap` run emits only records with its manifest's `run_id`. (24.33) A run with `max_concurrency` above 1 has no record whose `response_id` belongs to another call than the one the record is about, and every Response_ID occurs on at least one record. (24.34) No record contains the full text of a prompt, system prompt, Response or raw judge output. (24.35) The run emits exactly one Mapping_Line per Response_ID, checked on a first run, on a rerun over a populated cache (cache hits) and on a cost-capped run (Paid_Calls not made), and the four values on each line give its `response_id` through `compute_response_id`. (24.36) With `max_concurrency` above 1, every `response_id` on any record has a Mapping_Line with the same `response_id` and `run_id`; as the mirror case, no record of the judging, analysis or `shared.http` loggers contains a candidate value in its message or `extra`. `estimate_run` emits no `run_id`.
- **Judge independence (24.37, 8.3, 10.2, 22.17).** In `judging/tests/test_judge_independence.py` and `runs/tests/test_pipeline_e2e.py`: a Judge_Input, the judge prompt built from it, the `Judgement` and the judgement cache key hold no Candidate_Identity value; two calls with the same Judge_Input (apart from `response_id`) and Rubric yield the same cache key and the second is a cache hit; and, as the mirror case, a different task prompt, response text, judge model id, parameter or rubric hash yields a different key. At pipeline level, with a FakeProvider that returns identical text for two candidates, the judge prompt is unchanged when only the Candidate_Identity of the Response changes, and the second judgement is served from cache with its own `response_id`. A recording FakeProvider asserts the messages sent to the Judge_Model contain no task id, model id or condition name.
- **Source scan (22.15, 22.16, `src/eval_skeleton/tests/test_log_context.py`).** An AST test over the source of the five modules and `shared.http` fails on any call to a logger method (`debug`, `info`, `warning`, `error`, `exception`, `log`) that does not go through the `log` helper. A second AST test over `judging` and `shared.http` fails on any function parameter named `task_id`, `candidate_model_id`, `candidate_model_ids`, `condition`, `condition_name` or `sample_index`, and on any logging-call argument that references those names or the `fields` parameter. A third AST test over `analysis` fails on any function parameter or model field named `candidate_model_id`, `candidate_model_ids`, `model_id`, `condition`, `condition_name` or `sample_index`, and on any logging-call argument that references those names, a Task `id` (`task_id`, `.id` of a Task, `group_ids`), or the `fields` parameter, because `analysis` may receive Task `id` values as data (11.11) but never logs them. `generation` and `runs` are excluded from these tests. `test_log_context.py` also holds the `LogContext` tests (Property 53).
- **Analysis boundary (24.38, 11.10, 11.11, 22.16).** `analysis/tests/test_signatures.py` inspects the signature of every function in the `__all__` of the Analysis_Module and fails if a parameter is named or annotated as a Candidate_Model id or a Condition name, and inspects the fields of every exported pydantic model for the same. `analysis/tests/test_logging.py` runs every exported function with `caplog` on data whose Task `id` values are distinctive strings and asserts that every record from an `eval_skeleton.modules.analysis` logger has a message and `extra` fields that contain no Task `id`, no Candidate_Model id, no Condition name and no sample index, and that its `extra` holds `run_id` at most. Property 58 covers the same logging claim over generated inputs.
- **Group_Tables (24.39, 18.15, 20.15).** `runs/tests/test_grouping.py` runs the example Run_Config (two Candidate_Models, two Conditions, k=3) and asserts that `group_tables` holds one Group_Table for each of the four Groups, keyed by Candidate_Model id and Condition name, and that each equals the result of calling the Analysis_Module on the plain data of that Group alone. Mirror case: no Group_Table and no part of the written file holds a Rate or a Bootstrap_Interval, and `inspect.signature(execute_run)` has no Scoring_Function parameter. A CLI test runs the example config and checks that the written file holds the four Group_Tables and no `rates` key. A cost-capped run test checks that a Group with no completed call still has a Group_Table with zero counts. A test with a model id and a Condition name that contain `|` and `/` checks that the nested keys stay unambiguous. Properties 56 and 57 cover the same behavior over generated configs.
- **split_groups and app-side recompute (24.40 to 24.42, 26.1 to 26.11).** `runs/tests/test_groups.py` has three groups of tests. (24.40) Runs the example Run_Config with `FakeProvider`, calls `split_groups`, applies two different Scoring_Functions to every Group_Data through `analysis.score` and `analysis.rates_from_outcomes`, and asserts that the provider call counter is unchanged between the end of the run and the end of both scorings and that the two Scoring_Functions give different Rates for at least one Group; Property 62 covers the same claim over generated configs. (24.41) Properties 59, 60 and 61 over `run_results()`. (24.42) Example tests: the Group_Data come in the fixed (Candidate_Model, Condition) order of the Run_Config; error Responses and error Judgements stay in their Group_Data, marked; a pair with no Responses gives an empty Group_Data (mirror case of a Group_Data with Responses); the items of a Group_Data follow Task position and then sample index even when `units` is shuffled; a `group_tables` check that `build_group_tables` equals the analysis result on each Group_Data; and a type scan that no field of `GroupData` or `GroupItem` is annotated with a type owned by the Generation_Module.
- **Length bias, response ids, agreement (24.19 to 24.21).** A worked `length_bias` example with per-label mean length and r, a case with |r| above 0.3 (`flagged` true), a mirror case at or below 0.3, and the undefined cases returning `None` and no NaN. `compute_response_id` is deterministic, differs on any one changed value, differs for delimiter-position variants, and stays equal across two runs of the example Run_Config. `agreement_report` covers a calibration item with no Judgement, a Judgement with no calibration item, an error Judgement, kappa and confusion matrix over matched items only, and a duplicated Response_ID rejected with line numbers.

### Quality gates

`uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` (includes the unchanged `test_smoke.py`), `uv run lint-imports`. All tests run with no network access; `OpenRouterProvider` tests use `httpx.MockTransport` exclusively. If a dependency is added, `requirements.txt` is regenerated with `uv export --format requirements-txt --no-hashes --no-dev -o requirements.txt` and the reason is recorded in `docs/decisions.md` (25.5). scipy and scikit-learn are not added (25.6).

## Notes and Open Decisions

No design decision remains open: the provider fields (Requirements 15.1, 15.12 to 15.16), the paid-calls-only cost cap (16.8, 16.16), the candidate-free judging boundary (8.3, 18.7, 22.14 to 22.17), the grouping split between `runs` and `analysis` (11.10, 18.15) and the `split_groups` route by which apps compute rates (26.1 to 26.11; the CLI has no scoring hook and stays as it is) are all settled in this design.

Decided consequence, not an open item: because the sample index is not part of the judgement cache key (10.2), identical response text for the same task prompt shares one judgement, even across samples, candidates and conditions.

## docs/decisions.md content

This design adds the following one-sentence entries (Requirements 23.9, 25.11):

- Prompt tokens are estimated as `ceil(characters / 4)` with no tokenizer dependency, each non-cached call is charged its full completion allowance (`max_tokens` or `judge_max_tokens`) at the Price_List price, and the Cost_Estimate uses the Price_List only, so it is an upper bound for calls that miss the cache.
- The Reported_Cost is used only for Actual_Spend, falling back to Price_List price times actual tokens, and cache hits add zero spend.
- Content hashes are computed over each pydantic model's canonical JSON dump (sorted keys, no whitespace), not the raw YAML text, so formatting, comments and key order never affect the hash.
- Refused manifests are written to a `refused/` subfolder inside the run's output directory, and `list_runs` scans only the top level, so a refused run can never be listed or shown by an app.
- `--estimate-only` is an Estimate_Only_Check that never writes a file: over the cap or under any other refusal condition it prints the reason, states that the run would be refused and exits with the refusal code.
- Concurrency uses one shared `asyncio.Semaphore(max_concurrency)` across generation and judge calls together, counting them as one pool per Requirement 18.10.
- `generation` and `judging` each export `is_cached` so that `runs` can decide which calls hit the cache without reading cache files.
- `FakeProvider` seeds its random generator from a SHA-256 of the canonical call inputs, not Python's salted `hash`, so output is stable across processes.
- The cost cap stops paid (cache-miss) calls only, because a call served from cache costs nothing, so a run is `stopped_cost_cap` only when at least one paid call was not made and is `completed` otherwise.
- A Run_Config selects its provider with `provider` (`openrouter` by default, or `fake`) and configures the FakeProvider with a `fake_provider` block that is required for `fake` and rejected for `openrouter`, so a config never carries settings the run would ignore.
- The Log_Context (`run_id`, `response_id`) is an immutable object passed explicitly through calls and turned into the `extra` argument of each standard `logging` call, instead of a `contextvars` variable, a filter or shared state, because 22.12 forbids shared mutable state and explicit passing is safe under asyncio tasks and threads without a new dependency.
- Log lines are joined on `response_id`: `runs` emits one Mapping_Line per Response_ID that states the four candidate values, and every other record carries only `run_id` and `response_id`, so `judging`, `analysis` and `shared.http` never receive or log candidate values.
- Log lines record prompts, Responses and raw judge outputs as character counts only, through one `chars()` helper, so a secret or a long text cannot reach a log by interpolation.
- The judgement cache key is the judge model id, the judge prompt, the judge parameters and the rubric hash, with no sample index and no Response_ID, so identical response text for the same task prompt shares one judgement.
- `runs` splits results into Groups by Candidate_Model and Condition and calls `analysis` once per Group on plain lists, so `analysis` never receives or returns a model id or Condition name and its log records can never identify one.
- Group_Tables are stored in the Run_Result as nested mappings (model id, then Condition name) and hold n, error counts, consistency and length bias only, because outcomes are app-defined and `runs` computes no Rate.
- `runs` computes no Rate and receives no Scoring_Function, and apps compute Rates and Bootstrap_Intervals from a saved Run_Result through `split_groups` and `analysis.score` and `rates_from_outcomes`, so a change of scoring needs no paid call (25.13).
- `split_groups` is a pure function of the Run_Result that returns plain Group_Data (Task, Judgement, response length, Response_ID, sample index, error flag) with no generation type, so `analysis` never imports `generation`.
- The Run_Result stores its Tasks, its model and Condition order and one Response_ID-to-identity record per Response, because a Response carries only its opaque Response_ID and `split_groups` has no other source for them.
- `bootstrap_ci` and `rates_from_outcomes` sort groups into a canonical order before resampling, so reordering the items of a Group never changes an interval.
- `analysis` may receive Task `id` values as data (scoring, `ScoringError`, task-level resampling) but never writes one to a log, and its records carry `run_id` only.
- `resolve_family` and `families_conflict` live in `runs` instead of `judging`, because they take Candidate_Model ids, which `judging` must not receive.
