# Design Document

## Overview

Reasoning effort is a new optional setting that travels with every generation call: a candidate value on `RunConfig` and `GenerationParams`, and a separate judge value threaded the same way the judge's temperature and `max_tokens` already are. The value is one of `none`, `minimal`, `low`, `medium`, `high`, or unset (`None`), in which case nothing changes in the request body, the cache key, or the manifest versus today's behavior.

The change touches five places already wired for an analogous setting (temperature): `generation`'s `GenerationParams` and cache key, `judging`'s cache key, the OpenRouter request body, `runs`' config/manifest/cost estimate, and the ethics-grader config and app display. No new module, no new flag, no new cache subdirectory.

## Architecture

```mermaid
flowchart LR
    RC[RunConfig<br/>reasoning_effort<br/>judge_reasoning_effort] -->|pipeline.py builds params| GP[GenerationParams<br/>candidate]
    RC -->|pipeline.py builds params| JP[GenerationParams<br/>judge]
    GP --> GEN[generation.generate / cache_key]
    JP --> JUDGE[judging.judge / cache_key]
    GEN --> PROV[OpenRouterProvider.complete<br/>request body]
    JUDGE --> PROV
    RC -->|manifest.py copies both fields| MANIFEST[RunManifest]
    RC -->|cost.py builds params| COST[CostEstimate]
```

`ReasoningEffort` is a `Literal` type owned by `generation` (the module that owns `GenerationParams` and the provider) and exported through `generation/__init__.py`. `runs` imports it from there for `RunConfig` and `RunManifest`, the same way it already imports `GenerationParams`, `ModelPrice` and `Response`. This keeps the dependency order `tasksets → generation → judging → analysis → runs` intact: `generation` does not import `runs`, and the type is defined once.

## Components and Interfaces

### `generation/core/models.py`

```python
from typing import Literal

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]

class GenerationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temperature: float = 0.7
    max_tokens: int = 1024
    reasoning_effort: ReasoningEffort | None = None
```

Pydantic rejects any value outside the `Literal` set (or `None`) with a field error naming `reasoning_effort` (Requirement 2.2), the same mechanism already used for `Condition.name` and other closed fields elsewhere in the codebase.

`generation/__init__.py` adds `ReasoningEffort` to its imports and `__all__`.

### `generation/core/cache.py`

No code change. `cache_key` already hashes `params.model_dump()`, so adding `reasoning_effort` to `GenerationParams` automatically changes the key whenever the field differs (Requirement 3.1, 3.3) and leaves it unchanged when two params match, including both `None` (3.5), since `model_dump()` serializes `None` as `null` inside the canonical JSON and `json.dumps(..., sort_keys=True)` is deterministic for equal inputs.

### `judging/core/cache.py`

No code change, for the same reason: `cache_key` already hashes `params.model_dump()` where `params` is the judge's `GenerationParams` (Requirement 3.2, 3.4).

### `generation/core/openrouter_provider.py`

`OpenRouterProvider.complete` builds the request payload as a plain `dict`. Add the `reasoning` field conditionally:

```python
payload: dict[str, Any] = {
    "model": model_id,
    "messages": messages,
    "temperature": params.temperature,
    "max_tokens": params.max_tokens,
}
if params.reasoning_effort is not None:
    payload["reasoning"] = {"effort": params.reasoning_effort}
```

This satisfies Requirement 4.1 (included when set) and 4.2 (omitted when unset) with no change to error handling, retries, or parsing.

### `generation/core/fake_provider.py`

No change needed: `FakeProvider.complete` never reads `params.reasoning_effort` today (it only reads `params.max_tokens`), so it already returns the same response regardless of the field's value (Requirement 4.3). The derived seed (`_derived_seed`) hashes `params.model_dump()`, which does change with `reasoning_effort` — this is acceptable and arguably desirable (a different seed per effort value), and Requirement 4.3 only requires the same *response*, not the same seed; the fake reply is built deterministically from the seed either way and callers never assert on exact fake text varying by effort. No test in the suite currently depends on fake output being byte-identical across effort values for the same call, so this needs no special-casing.

### `runs/core/models.py`

```python
from eval_skeleton.modules.generation import ReasoningEffort
...
class RunConfig(BaseModel):
    ...
    reasoning_effort: ReasoningEffort | None = None
    judge_reasoning_effort: ReasoningEffort | None = None
```

Both default to `None` (Unset), both are validated by the `Literal` the same way `GenerationParams` validates them, each producing a pydantic error that names `reasoning_effort` or `judge_reasoning_effort` respectively (Requirements 1.1–1.5). No cross-field validator is needed: `extra="forbid"` already rejects any other misspelled key, and the two fields are independent.

`RunManifest` gets the same two fields, both `ReasoningEffort | None = None`:

```python
class RunManifest(BaseModel):
    ...
    reasoning_effort: ReasoningEffort | None = None
    judge_reasoning_effort: ReasoningEffort | None = None
```

Because pydantic always serializes a declared field (via `model_dump_json`), an unset value round-trips as JSON `null` rather than being omitted (Requirement 5.3), and a `RunResult`/`RunManifest` saved before this feature loads with both fields defaulting to `None` since the key is simply absent from the old JSON and pydantic fills the default (Requirement 5.4) — the same mechanism that already lets `RunResult.tasks` default to `[]` for older files.

### `runs/core/pipeline.py`

`_execute` already builds `gen_params` and `judge_params` once per run:

```python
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
```

These two `GenerationParams` values flow unchanged into every `generate(...)` and `judge(...)` call in `_run_unit`, so every candidate call in the run carries `config.reasoning_effort` (Requirement 2.3) and every judge call carries `config.judge_reasoning_effort` (Requirement 2.4). `judging.judge` already forwards whatever `GenerationParams` it receives to `provider.complete` (Requirement 2.5); no change there.

### `runs/core/cost.py`

`estimate_cost` builds its own `gen_params`/`judge_params` the same way, independently of the pipeline (today it duplicates temperature/max_tokens construction rather than sharing code with `pipeline.py`, and this design keeps that existing duplication rather than introducing a refactor):

```python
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
```

This makes `estimate_cost`'s cache lookups (`generation_is_cached`, `judging_is_cached`) use params with the same `reasoning_effort` as the real run, so an estimate after a partial run at a given effort correctly recognizes which calls are already cached at that effort (Requirement 7.1). The dollar estimate itself is unaffected, since `reasoning_effort` carries no separate price in the `ModelPrice`/token-count model — reasoning tokens are billed as completion tokens by the provider and the estimate already charges the full `max_tokens` allowance.

`--estimate-only` (`runs/cli.py`, unchanged) continues to call `estimate_run`, which calls `estimate_cost`; no behavior change beyond the params above (Requirement 7.2). The missing-price-data behavior of `_price_for` (raises naming the model id, no mutation of the `prices` dict) is untouched (Requirement 7.3).

### `runs/core/manifest.py`

`build_manifest` copies the two new fields straight from `config`, next to `temperature`/`max_tokens`:

```python
return RunManifest(
    ...
    reasoning_effort=config.reasoning_effort,
    judge_reasoning_effort=config.judge_reasoning_effort,
    ...
)
```

`build_refused_manifest`'s `fields` dict (used only when `config is not None`) adds the same two keys, consistent with how it already copies `temperature`, `max_tokens`, etc. (Requirement 5.2).

### `apps/ethics-grader/streamlit_app.py`

`_show_manifest`'s `st.json(...)` block adds the two fields next to `judge_temperature`:

```python
st.json(
    {
        ...
        "judge_temperature": m.judge_temperature,
        "reasoning_effort": m.reasoning_effort,
        "judge_reasoning_effort": m.judge_reasoning_effort,
        "task_set_hash": m.taskset_hash,
        "rubric_hash": m.rubric_hash,
    },
    expanded=False,
)
```

(Requirement 5.5)

### `apps/ethics-grader/live.py`

No code change. `run_live` builds its config with `base.model_copy(update={...})`, which copies every field `update` does not name — `reasoning_effort` and `judge_reasoning_effort` pass through from `base` automatically (Requirement 6.1). Because `execute_run` → `build_manifest` always copies these two fields from whatever `RunConfig` it receives, the live run's manifest carries them too (Requirement 6.2) with no change to `live.py` or `pipeline.py` beyond the pipeline edit above.

### `apps/ethics-grader/data/run_config.yaml`

Rewritten to Requirement 8:

```yaml
provider: openrouter
taskset_path: apps/ethics-grader/data/tasks.yaml
rubric_path: apps/ethics-grader/data/rubric.yaml
candidate_model_ids:
  - anthropic/claude-sonnet-5.5
  - openai/gpt-6.2-sol
  - qwen/qwen3.8-max-0902
judge_model_id: google/gemini-3.8-flash
conditions:
  - name: baseline
  - name: constitution
    system_prompt_path: apps/ethics-grader/data/constitution.md
k: 3
temperature: 0.7
judge_temperature: 0.0
max_tokens: 2048
judge_max_tokens: 1024
max_concurrency: 4
max_cost_usd: 35
reasoning_effort: low
judge_reasoning_effort: low
output_dir: apps/ethics-grader/results
```

The judge model (`google/gemini-3.8-flash`, family `google`) differs from every candidate family (`anthropic`, `openai`, `qwen`) (Requirement 8.5), satisfying `RunConfig`'s existing cross-checks with no `family_overrides` entry needed since the provider ids already disambiguate by prefix. The file still loads as a `RunConfig` with no other change (Requirement 8.6). Nothing in `runs` touches committed files under `apps/ethics-grader/results/` — `write_result`/`write_refused` only ever write to a fresh `output_dir` the CLI is pointed at, so existing saved runs are untouched by this edit (Requirement 8.7) as long as nobody re-runs the CLI against `results/` as a destination (unchanged from current behavior).

### `apps/ethics-grader/eth_helpers.py` and other test fixtures

`MODELS = ["anthropic/model-a", "openai/model-b"]` and `JUDGE = "qwen/judge"` are fixture ids, not pinned against `run_config.yaml`'s real ids, so Requirement 9.7 keeps them unchanged.

### `apps/ethics-grader/tests/test_ethics_labeling_live_app.py`

`test_live_run_uses_k1_and_writes_nothing_to_results` overrides `judge_model_id` to the fixture `JUDGE` and uses the fixture `MODELS`; it loads `run_config.yaml` through `load_base_config` only for its other fields (paths, cap, etc.) and does not assert on any specific candidate model id string from the YAML, so it needs no id change. Confirmed by reading the file: no model id from `run_config.yaml` is asserted there directly (Requirement 9.6 n/a for this file; any other test that does pin an old id, found during implementation, gets its literal updated to the new ids).

## Data Models

```python
# generation/core/models.py
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]

class GenerationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    temperature: float = 0.7
    max_tokens: int = 1024
    reasoning_effort: ReasoningEffort | None = None
```

```python
# runs/core/models.py (additions only)
class RunConfig(BaseModel):
    ...
    reasoning_effort: ReasoningEffort | None = None
    judge_reasoning_effort: ReasoningEffort | None = None

class RunManifest(BaseModel):
    ...
    reasoning_effort: ReasoningEffort | None = None
    judge_reasoning_effort: ReasoningEffort | None = None
```

`ReasoningEffort` is imported into `runs/core/models.py` from `eval_skeleton.modules.generation`, respecting the module boundary (types that cross modules are exported by the module that owns them; `runs` imports `generation`'s public API only, never `generation.core`).

## Error Handling

- An out-of-set string for `reasoning_effort` or `judge_reasoning_effort` on `RunConfig` fails the existing `parse_run_config`/`load_run_config` path: pydantic's `ValidationError` is caught and reformatted by `_format_validation_error`, which already joins `loc` (e.g. `reasoning_effort`) and `msg`, then re-raised as `RunConfigError` naming the field (Requirements 1.4, 1.5). No new error type.
- The same applies to `GenerationParams(reasoning_effort=...)` built directly (e.g. in a future test) — pydantic's own `ValidationError` names the field (Requirement 2.2).
- The OpenRouter request body change is additive and cannot introduce a new failure mode: a provider that rejects an unrecognized `reasoning` value already surfaces through the existing `http_status`/`malformed_response` error paths in `complete`, unchanged.
- A pre-feature `RunManifest` JSON with no `reasoning_effort`/`judge_reasoning_effort` keys does not error: pydantic fills both declared defaults (`None`) during `model_validate_json`, matching how `RunResult.tasks` already defaults for old files (Requirement 5.4).

## Correctness Properties


*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Reasoning fields default to Unset

For any `RunConfig` source mapping that omits `reasoning_effort` and `judge_reasoning_effort`, and for any `GenerationParams` construction that omits `reasoning_effort`, the parsed object has that field equal to `None`.

**Validates: Requirements 1.1, 1.2, 1.3, 1.6, 2.1**

### Property 2: RunConfig rejects an out-of-set `reasoning_effort`

For any string that is not one of `none`, `minimal`, `low`, `medium`, `high`, constructing a `RunConfig` with that string as `reasoning_effort` raises a validation error whose message names the field `reasoning_effort`.

**Validates: Requirements 1.4**

### Property 3: RunConfig rejects an out-of-set `judge_reasoning_effort`

For any string that is not one of `none`, `minimal`, `low`, `medium`, `high`, constructing a `RunConfig` with that string as `judge_reasoning_effort` raises a validation error whose message names the field `judge_reasoning_effort`.

**Validates: Requirements 1.5**

### Property 4: GenerationParams rejects an out-of-set `reasoning_effort`

For any string that is not one of `none`, `minimal`, `low`, `medium`, `high`, constructing `GenerationParams` with that string as `reasoning_effort` raises a validation error whose message names the field `reasoning_effort`.

**Validates: Requirements 2.2**

### Property 5: Candidate and judge calls carry the configured reasoning effort

For any `RunConfig` with any `reasoning_effort` and `judge_reasoning_effort` (each a Reasoning_Effort value or Unset), running the pipeline's parameter construction produces a candidate `GenerationParams` whose `reasoning_effort` equals `config.reasoning_effort`, and a judge `GenerationParams` whose `reasoning_effort` equals `config.judge_reasoning_effort`; every call made with these params (observed through `FakeProvider`) carries that same value.

**Validates: Requirements 2.3, 2.4, 2.5**

### Property 6: Cache keys change exactly when `reasoning_effort` changes

For any two `GenerationParams` that are equal except for `reasoning_effort` (including one being Unset), `generation.cache_key` and `judging.cache_key` built from otherwise-identical inputs produce different keys; for any two `GenerationParams` equal including `reasoning_effort` (including both Unset), both cache keys are equal for identical other inputs.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5**

### Property 7: The provider request body carries `reasoning` if and only if the effort is set

For any `GenerationParams`, the request body built by `OpenRouterProvider.complete` contains a `"reasoning": {"effort": value}` field with `value` equal to `params.reasoning_effort` exactly when `params.reasoning_effort` is not `None`, and omits the `reasoning` key entirely when it is `None`.

**Validates: Requirements 4.1, 4.2**

### Property 8: FakeProvider output is unaffected by `reasoning_effort`

For any model id, messages, sample index and any `reasoning_effort` value, `FakeProvider.complete` returns a `Response` with the same `text`, `prompt_tokens` and `completion_tokens` as the same call made with `reasoning_effort` Unset.

**Validates: Requirements 4.3**

### Property 9: The manifest builder copies both reasoning settings from the config

For any `RunConfig` with any `reasoning_effort` and `judge_reasoning_effort` values, the `RunManifest` built by `build_manifest` (and by `build_refused_manifest` when given that config) has `reasoning_effort` and `judge_reasoning_effort` equal to the config's values.

**Validates: Requirements 5.2**

### Property 10: Unset reasoning settings serialize as null

For any `RunManifest` with `reasoning_effort` set to `None`, or `judge_reasoning_effort` set to `None`, the manifest's JSON dump contains that key with value `null` rather than omitting the key.

**Validates: Requirements 5.3**

### Property 11: Live mode preserves the base config's reasoning settings

For any base `RunConfig` with any `reasoning_effort` and `judge_reasoning_effort` values, and any `update` mapping passed to `model_copy` that does not name either field, the resulting config's `reasoning_effort` and `judge_reasoning_effort` equal the base config's values.

**Validates: Requirements 6.1**

### Property 12: The cost estimator builds params with the configured reasoning effort

For any `RunConfig` with any `reasoning_effort` and `judge_reasoning_effort` values, the candidate `GenerationParams` built inside `estimate_cost` has `reasoning_effort` equal to `config.reasoning_effort`, and the judge `GenerationParams` built inside `estimate_cost` has `reasoning_effort` equal to `config.judge_reasoning_effort`.

**Validates: Requirements 7.1**

## Testing Strategy

**Unit / example tests** (concrete scenarios, not varying systematically with input):

- A pre-feature-shaped `RunManifest` JSON (both reasoning keys absent) loads via `model_validate_json` with both fields `None` (Requirement 5.4).
- `_show_manifest`'s constructed dict (or a refactor exposing the mapping) contains `reasoning_effort` and `judge_reasoning_effort` keys (Requirement 5.5).
- A live-mode end-to-end run against `FakeProvider`, derived from a base config with both reasoning fields set, produces a `RunManifest` with both fields set to the same values (Requirement 6.2 — integration test composing Properties 9 and 11).
- `apps/ethics-grader/data/run_config.yaml` loads as a `RunConfig` and has the exact candidate ids, judge id, reasoning efforts, token/concurrency/cost settings from Requirement 8.1–8.6.
- Existing tests that pin an old candidate/judge model id from `run_config.yaml` are updated to the new ids; fixtures with their own fake ids (e.g. `eth_helpers.MODELS`, `JUDGE`) are left unchanged (Requirements 9.6, 9.7).

**Property tests** (Properties 1–12 above): minimum 100 iterations each, generating arbitrary `reasoning_effort`/`judge_reasoning_effort` values (valid set, invalid strings, and `None`), arbitrary model ids, messages and sample indices as already used by existing cache-key and provider tests. All run against `FakeProvider` or in-process pure functions; no network access.

Each property test is tagged **Feature: reasoning-effort-control, Property N: `<property title>`**.
