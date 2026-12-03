# Implementation Plan: Reasoning Effort Control

## Overview

Add an optional `reasoning_effort` (candidates) and `judge_reasoning_effort` (judge) setting. The type lives in `generation`, flows through `GenerationParams` into the cache keys and the OpenRouter request body, and `runs` copies it into the config, manifest and cost estimate. Then the ethics-grader config, app display, tests and decision note are updated, and the quality gates and `--estimate-only` are run. Implementation language: Python 3.12.

## Tasks

- [x] 1. Add reasoning effort to the generation module
  - [x] 1.1 Add `ReasoningEffort` and the `GenerationParams.reasoning_effort` field
    - In `src/eval_skeleton/modules/generation/core/models.py` add `ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]` and `reasoning_effort: ReasoningEffort | None = None` on `GenerationParams`
    - Export `ReasoningEffort` from `generation/__init__.py` (import and `__all__`)
    - Leave both `cache_key` functions and `FakeProvider` unchanged; they already hash `params.model_dump()`
    - _Requirements: 2.1, 2.2, 3.1, 3.2, 4.3_

  - [x] 1.2 Send `reasoning` in the OpenRouter request body only when set
    - In `generation/core/openrouter_provider.py`, add `payload["reasoning"] = {"effort": params.reasoning_effort}` only when `params.reasoning_effort is not None`
    - _Requirements: 4.1, 4.2_

  - [x] 1.3 Write tests for the request body
    - Capture the payload sent by `OpenRouterProvider.complete` with a stubbed HTTP transport (no network)
    - Case set: body contains `"reasoning": {"effort": <value>}` for each of the five values
    - Case unset: body has no `reasoning` key
    - _Requirements: 4.1, 4.2, 9.1, 9.2, 9.8_

  - [ ]* 1.4 Write property test for the request body
    - **Property 7: The provider request body carries `reasoning` if and only if the effort is set**
    - **Validates: Requirements 4.1, 4.2**

  - [x] 1.5 Write tests for cache keys and `GenerationParams` validation
    - Generation cache: keys differ when only `reasoning_effort` differs (including set vs unset); keys equal when both are the same, including both unset
    - Judgement cache: the same two cases with the judge's `GenerationParams`
    - `GenerationParams(reasoning_effort="bogus")` raises a validation error that names `reasoning_effort`
    - _Requirements: 2.2, 3.1, 3.2, 3.3, 3.4, 3.5, 9.3, 9.4_

  - [ ]* 1.6 Write property tests for params, cache keys and the fake provider
    - **Property 4: GenerationParams rejects an out-of-set `reasoning_effort`**
    - **Validates: Requirements 2.2**
    - **Property 6: Cache keys change exactly when `reasoning_effort` changes**
    - **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5**
    - **Property 8: FakeProvider output is unaffected by `reasoning_effort`**
    - **Validates: Requirements 4.3**
    - **Property 1 (GenerationParams part): the field defaults to Unset**
    - **Validates: Requirements 2.1**

- [x] 2. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 3. Thread reasoning effort through the runs module
  - [x] 3.1 Add the fields to `RunConfig` and `RunManifest`
    - In `src/eval_skeleton/modules/runs/core/models.py` import `ReasoningEffort` from `eval_skeleton.modules.generation` (public API only)
    - Add `reasoning_effort` and `judge_reasoning_effort`, each `ReasoningEffort | None = None`, to `RunConfig` and to `RunManifest`
    - _Requirements: 1.1, 1.2, 1.3, 1.6, 5.1, 5.3, 5.4_

  - [x] 3.2 Pass the settings into candidate and judge params in the pipeline and the cost estimator
    - In `runs/core/pipeline.py` set `reasoning_effort=config.reasoning_effort` on the candidate `GenerationParams` and `reasoning_effort=config.judge_reasoning_effort` on the judge `GenerationParams`
    - In `runs/core/cost.py` build both `GenerationParams` the same way; leave `_price_for` and the pricing data unchanged
    - _Requirements: 2.3, 2.4, 2.5, 7.1, 7.3_

  - [x] 3.3 Record the settings in the manifest
    - In `runs/core/manifest.py`, copy both values from the config in `build_manifest` and in the `fields` dict of `build_refused_manifest`
    - _Requirements: 5.2, 5.3_

  - [x] 3.4 Write tests for config validation and manifest loading
    - `RunConfig` with an unknown `reasoning_effort` fails with an error that names `reasoning_effort`; same for `judge_reasoning_effort` (via `parse_run_config` and direct construction)
    - A `RunConfig` that omits both fields loads with both `None`
    - A pre-feature manifest JSON (both keys absent) loads through `RunManifest.model_validate_json` and through `load_run` with both fields `None`
    - A manifest with unset values dumps both keys as `null`
    - Use fixtures under `runs/tests/fixtures/` or inline JSON; do not touch committed files in `apps/ethics-grader/results/`
    - _Requirements: 1.4, 1.5, 1.6, 5.3, 5.4, 8.7, 9.4, 9.5_

  - [x] 3.5 Write tests for params flow and manifest copy
    - With `FakeProvider`, a run with `reasoning_effort="low"` and `judge_reasoning_effort="high"` calls the provider with those values for candidate and judge calls respectively, and the manifest records both
    - Mirror case: a run with both unset calls with `None` and writes `null` in the manifest
    - `estimate_cost` builds params with the configured values, observed through cache lookups at the same effort
    - _Requirements: 2.3, 2.4, 5.2, 7.1, 9.8_

  - [ ]* 3.6 Write property tests for the runs module
    - **Property 1 (RunConfig part): reasoning fields default to Unset**
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.6**
    - **Property 2: RunConfig rejects an out-of-set `reasoning_effort`**
    - **Validates: Requirements 1.4**
    - **Property 3: RunConfig rejects an out-of-set `judge_reasoning_effort`**
    - **Validates: Requirements 1.5**
    - **Property 5: Candidate and judge calls carry the configured reasoning effort**
    - **Validates: Requirements 2.3, 2.4, 2.5**
    - **Property 9: The manifest builder copies both reasoning settings from the config**
    - **Validates: Requirements 5.2**
    - **Property 10: Unset reasoning settings serialize as null**
    - **Validates: Requirements 5.3**
    - **Property 12: The cost estimator builds params with the configured reasoning effort**
    - **Validates: Requirements 7.1**

- [x] 4. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Update the ethics-grader app, config, tests and docs
  - [x] 5.1 Show the reasoning fields in the manifest display
    - In `apps/ethics-grader/streamlit_app.py` `_show_manifest`, add `reasoning_effort` and `judge_reasoning_effort` to the `st.json` dict after `judge_temperature`
    - Leave `apps/ethics-grader/live.py` unchanged; `model_copy(update=...)` already keeps both fields
    - _Requirements: 5.5, 6.1, 6.2_

  - [x] 5.2 Update `apps/ethics-grader/data/run_config.yaml`
    - Candidates `anthropic/claude-sonnet-5.5`, `openai/gpt-6.2-sol`, `qwen/qwen3.8-max-0902`; judge `google/gemini-3.8-flash`
    - Set `reasoning_effort: low`, `judge_reasoning_effort: low`, `max_tokens: 2048`, `judge_max_tokens: 1024`, `max_concurrency: 4`, `max_cost_usd: 35`
    - Keep the other keys (paths, conditions, `k`, temperatures, `output_dir`) as they are
    - Do not edit anything under `apps/ethics-grader/results/`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7_

  - [x] 5.3 Update app tests that read the config
    - In `apps/ethics-grader/tests/test_ethics_data.py` (`test_run_config_is_valid_and_paths_resolve_from_repo_root`) assert the new candidate ids, judge id, both reasoning efforts, `max_tokens`, `judge_max_tokens`, `max_concurrency` and `max_cost_usd`
    - Check `apps/ethics-grader/tests/conftest.py` and `test_ethics_labeling_live_app.py` for pinned old model ids and replace only those that come from `run_config.yaml`
    - Leave `eth_helpers.MODELS` and `JUDGE` and other fixtures with their own fake ids unchanged
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 9.6, 9.7_

  - [x] 5.4 Write tests for the app display and live mode
    - A live run from a base config with both reasoning fields set, using `FakeProvider`, writes a manifest with the same two values and nothing to `results/`
    - The manifest dict shown by `_show_manifest` contains both keys (expose the mapping through a small helper if needed, without moving logic out of the app's UI role)
    - _Requirements: 5.5, 6.1, 6.2, 9.8_

  - [ ]* 5.5 Write property test for live mode
    - **Property 11: Live mode preserves the base config's reasoning settings**
    - **Validates: Requirements 6.1**

  - [x] 5.6 Add the decision sentence to `docs/decisions.md`
    - Append one sentence: reasoning effort is part of the cache keys and the manifest so a response cached or recorded at one effort is never taken for another, and it ships without a flag because unset keeps today's behaviour
    - _Requirements: 9.9_

- [x] 6. Run the quality gates
  - [x] 6.1 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports`
    - Fix any failure in the code or tests from this change, then rerun all four until they pass
    - Confirm `lint-imports` still passes with `runs` importing `ReasoningEffort` only from `eval_skeleton.modules.generation`
    - _Requirements: 9.8, 9.10, 9.11_

- [x] 7. Estimate the real run and report it
  - [x] 7.1 Run `uv run python -m eval_skeleton.modules.runs.cli --config apps/ethics-grader/data/run_config.yaml --estimate-only` from the repo root
    - Report the printed per-model and total estimated cost in USD, the cap (35) and whether the run would be refused
    - The run makes no provider call and writes no file; if `OPENROUTER_API_KEY` is missing the CLI exits 4 before estimating, so report that instead of editing config or provider settings
    - Report every model id the output lists as lacking pricing data, and do not edit the pricing data
    - _Requirements: 7.2, 7.3, 8.7_

## Notes

- Sub-tasks marked with `*` are optional property tests; the example tests the user listed (request body set/unset, cache key changes, unknown value rejected naming the field, old manifest loads with null) are required
- Each task references requirement clauses for traceability
- No flag is added; the feature is off while both settings are unset
- Property tests use `FakeProvider` and a stubbed HTTP transport; no test touches the network

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3", "1.5"] },
    { "id": 3, "tasks": ["1.4", "1.6"] },
    { "id": 4, "tasks": ["2"] },
    { "id": 5, "tasks": ["3.1"] },
    { "id": 6, "tasks": ["3.2", "3.3"] },
    { "id": 7, "tasks": ["3.4", "3.5"] },
    { "id": 8, "tasks": ["3.6"] },
    { "id": 9, "tasks": ["4"] },
    { "id": 10, "tasks": ["5.1", "5.2", "5.6"] },
    { "id": 11, "tasks": ["5.3", "5.4"] },
    { "id": 12, "tasks": ["5.5"] },
    { "id": 13, "tasks": ["6.1"] },
    { "id": 14, "tasks": ["7.1"] }
  ]
}
```
