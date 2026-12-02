# Implementation Plan: eval-skeleton-template

## Overview

This plan fills in the existing skeleton in dependency order: `shared`, then `tasksets`, `generation`, `judging`, `analysis` and `runs`, followed by the example fixtures, end-to-end and logging tests, and `docs/decisions.md`. Language is Python 3.12 with uv, pydantic v2, httpx, numpy and Hypothesis, as set by the design and the tech steering rule. Nothing under `apps/` changes. `pyproject.toml` already lists every dependency, `.gitignore` already ignores `.cache/`, and `.env.example` already holds the three existing variables, so `requirements.txt` is regenerated only if a task adds a dependency.

Each module keeps this layout: implementation under `core/`, public API in `__init__.py` with `__all__`, tests in `tests/`. Implementation tasks of one module that run in the same wave never edit the same file; `__init__.py` is edited by one task per wave. Every function and class gets a docstring. Each module checkpoint requires `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` to pass, with `src/eval_skeleton/tests/test_smoke.py` unchanged.

## Tasks

- [x] 1. Shared foundation and import-linter core isolation
  - [x] 1.1 Implement `shared.config`
    - In `src/eval_skeleton/shared/config/__init__.py` add `load_env`, `get_str`, `get_bool`, `get_int` and the constants for `OPENROUTER_API_KEY`, `APP_LIVE_RUNS_ENABLED` (default false) and `APP_LIVE_RUN_MAX_PROMPTS` (default 5)
    - Load `.env` with python-dotenv when the file exists; `required=True` raises an error that names the variable and never prints its value
    - _Requirements: 22.1, 22.3, 22.5_

  - [x] 1.2 Implement `shared.logging` with `LogContext`
    - In `src/eval_skeleton/shared/logging/__init__.py` and `context.py` add `get_logger`, the frozen `LogContext` (`for_run`, `for_call`, `extra`), `log(logger, level, msg, ctx, fields=...)` and `chars(text)`
    - `for_call` returns a new object and leaves the parent unchanged; `extra()` holds only the non-None keys among `run_id` and `response_id`; no `contextvars`, no module-level mutable state
    - _Requirements: 22.4, 22.7, 22.9, 22.10, 22.11, 22.12, 22.13, 25.12_

  - [x] 1.3 Add the core-isolation contracts and create `docs/decisions.md`
    - Create an empty `core/__init__.py` in each of the five module directories under `src/eval_skeleton/modules/` so every module named in a contract exists from the start
    - In `pyproject.toml` add one `forbidden` contract per module M, with `source_modules` set to the other four modules, `forbidden_modules` set to `eval_skeleton.modules.M.core` and `allow_indirect_imports = true`; this keeps each public `__init__` free to import its own `core` and avoids the self-import hits that a single five-by-five contract with `ignore_imports` would report
    - Run `uv run lint-imports` and confirm each contract passes, then confirm it fails on a temporary cross-module `core` import that you remove again; keep the three existing contracts and every other existing setting unchanged; record the per-module form as a deviation from the design's single contract in `docs/decisions.md`
    - Create `docs/decisions.md` with a heading and the first one-sentence entries (log context passed through `extra` per call, log lines joined on `response_id`, character counts only in logs)
    - _Requirements: 23.2, 23.3, 23.4, 23.5, 23.9, 25.2, 25.7, 25.12_

  - [x] 1.4 Implement `shared.http` with retry and backoff
    - In `src/eval_skeleton/shared/http/__init__.py` add `build_async_client(timeout_s=60.0)` and `send_with_retry(client, request, max_retries=3, log_ctx=None)` returning a response or a `RetryExhaustedError` value instead of raising
    - Retry on 429, any 5xx and `httpx.TimeoutException` with exponential backoff and jitter; return other 4xx immediately; log only status, attempt and delay through `log`
    - The function takes no model id, task id, condition or sample index
    - _Requirements: 5.2, 5.3, 5.4, 5.5, 5.7, 22.7, 22.16_

  - [ ]* 1.5 Write property test for `LogContext`
    - Create `src/eval_skeleton/tests/test_log_context.py`
    - **Property 53: Binding a call context never changes its parent**
    - **Validates: Requirements 22.9, 22.11, 22.12**

  - [ ]* 1.6 Write unit tests for `shared.config` and `shared.http`
    - Create `src/eval_skeleton/tests/test_shared.py` using `httpx.MockTransport` and `monkeypatch`, no network
    - Cover env defaults and flags, a missing required variable, retry on 429, 5xx and timeout, no retry on 404, and the exhausted-retries error value (mirror case: success after one retry)
    - _Requirements: 5.2, 5.3, 5.4, 5.5, 22.1, 22.3_

- [x] 2. Checkpoint - shared foundation
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass, ask the user if questions arise.

- [x] 3. Tasksets module
  - [x] 3.1 Implement models, loaders, serializers and hashes
    - Create `core/models.py` (`Task`, `TaskSet`, `Rubric`, `CalibrationItem`), `core/taskset_io.py` and `core/rubric_io.py` under `src/eval_skeleton/modules/tasksets/`
    - Add `load_taskset`, `dump_taskset`, `taskset_hash`, `load_rubric`, `dump_rubric`, `rubric_hash`, `TasksetValidationError`, `RubricValidationError`; hash the canonical JSON dump of the parsed model (sorted keys, no whitespace)
    - Reject duplicate task ids naming the id, missing `name`/`version`/`tasks`/labels/judge instructions naming the field, fewer than two labels, duplicate or empty label and flag definitions, and a flag named like a label
    - Wire these names into `__init__.py` with `__all__`
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.1, 3.2, 3.3, 23.1_

  - [x] 3.2 Implement the calibration set loader
    - Create `core/calibration_io.py` with `load_calibration_set(path, rubric)` and `CalibrationValidationError`; validate non-empty `response_id` and a label in the rubric label set, report line numbers, reject a duplicated Response_ID naming it and both line numbers
    - Export it in `__init__.py`
    - _Requirements: 13.9, 13.10_

  - [x] 3.3 Implement the validation command
    - Create `core/validate.py` (logic) and a thin `src/eval_skeleton/modules/tasksets/validate.py` with a `__main__` guard that calls it, so `python -m eval_skeleton.modules.tasksets.validate <file>` works without editing `__init__.py`; print kind, name, version and hash and exit 0, or print errors and exit 1
    - _Requirements: 3.4, 3.5_

  - [ ]* 3.4 Write property tests for task sets
    - Create `tests/test_taskset.py` with Hypothesis strategies `tasks()` and task sets
    - **Property 1: TaskSet round trip**
    - **Property 2: Task field validation**
    - **Property 3: Duplicate task id rejected**
    - **Validates: Requirements 1.2, 1.3, 1.6**

  - [ ]* 3.5 Write property tests for rubrics
    - Create `tests/test_rubric.py` with a `rubrics()` strategy that injects name collisions
    - **Property 4: Rubric round trip**
    - **Property 5: Rubric label and flag validation**
    - **Validates: Requirements 2.2, 2.3, 2.5, 2.7**

  - [ ]* 3.6 Write property test for content hashes
    - Create `tests/test_hash.py`
    - **Property 6: Content hash is formatting-invariant and content-sensitive**
    - **Validates: Requirements 3.2, 3.3**

  - [ ]* 3.7 Write unit tests for calibration loading and the validate command
    - Create `tests/test_calibration.py`, `tests/test_validate_cli.py` and `tests/fixtures/` with a tiny valid and invalid YAML and JSONL
    - Cover a label outside the rubric with its line number, a duplicated Response_ID with both line numbers, exit code 0 for a valid file and non-zero for an invalid file
    - _Requirements: 1.4, 2.4, 3.4, 3.5, 13.9, 13.10_

- [x] 4. Checkpoint - tasksets
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass, ask the user if questions arise.

- [x] 5. Generation module
  - [x] 5.1 Implement models, provider protocol, response id and token estimate
    - Create `core/models.py` (`ModelPrice`, `Response`, `ErrorDetail`, `GenerationParams` with defaults temperature 0.7 and `max_tokens` 1024), `core/provider.py` (`ModelProvider` Protocol with async `complete(..., log_ctx)` and async `price_list()`) and `core/response_id.py` (`compute_response_id`, `token_estimate`)
    - `compute_response_id` is the first 16 hex characters of SHA-256 over the compact JSON array of the four values; `token_estimate` is characters of all message contents divided by 4, rounded up
    - _Requirements: 4.1, 7.2, 7.6, 7.8, 7.9, 16.2_

  - [x] 5.2 Implement `FakeProvider`
    - Create `core/fake_provider.py` with `seed`, `failure_rate`, `scripted_failures`, `scripted_judge_replies`, `prices` and `reports_cost`
    - Seed a local `random.Random` from SHA-256 of the canonical call inputs; decide failures from a derived seed so they do not depend on call order; cap text at `4 * max_tokens` characters; prompt tokens equal `token_estimate(messages)`; completion tokens equal characters divided by 4 rounded up; `price_list()` returns exactly the configured prices; Reported_Cost is set only for models whose `reports_cost` is true; no network
    - _Requirements: 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 4.11, 4.12_

  - [x] 5.3 Implement `OpenRouterProvider`
    - Create `core/openrouter_provider.py`: read the key through `shared.config` and raise `OpenRouterConfigError` naming `OPENROUTER_API_KEY` when absent; send temperature and `max_tokens`; 60 s timeout; use `shared.http.send_with_retry`; return an `ErrorDetail` Response instead of raising; map the reported cost and the returned model id
    - `price_list()` calls the OpenRouter models endpoint, parses per-token prices and memoizes them in memory
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 22.5_

  - [x] 5.4 Implement the response cache, `generate` and `is_cached`
    - Create `core/cache.py` and `core/service.py`: cache under `.cache/generation/<key>.json` keyed by model id, messages, params and sample index; atomic write via temp file and `os.replace`; unparseable files count as a miss with a warning; error Responses are never written
    - `generate` and `is_cached` rebind `response_id` to the current call and set `cache_hit`; `is_cached` never calls a provider; log through `log` with `log_ctx`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10, 7.1, 7.6_

  - [x] 5.5 Wire the generation public API
    - Export `ModelProvider`, `ModelPrice`, `Response`, `ErrorDetail`, `GenerationParams`, `FakeProvider`, `OpenRouterProvider`, `OpenRouterConfigError`, `generate`, `is_cached`, `compute_response_id`, `token_estimate` in `__init__.py` `__all__`
    - _Requirements: 4.2, 6.10, 7.9, 23.1, 23.2_

  - [ ]* 5.6 Write property tests for `FakeProvider`
    - Create `tests/test_fake_provider.py` with `price_tables()` and `message_lists()` strategies
    - **Property 7: FakeProvider determinism**
    - **Property 8: FakeProvider token and length accounting**
    - **Property 9: FakeProvider failure determinism**
    - **Property 10: FakeProvider price list and reported cost**
    - **Property 37: Token estimate rounds characters over four upward**
    - **Validates: Requirements 4.3, 4.5, 4.6, 4.9, 4.10, 4.11, 4.12, 16.2**

  - [ ]* 5.7 Write property tests for the generation cache
    - Create `tests/test_cache.py` using a counting provider
    - **Property 11: Generation cache key sensitivity and hit behavior**
    - **Property 12: Error responses are never cached**
    - Add examples for a corrupt cache file treated as a miss and for concurrent atomic writes
    - **Validates: Requirements 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10**

  - [ ]* 5.8 Write property test for response ids
    - Create `tests/test_response_id.py` with a `response_id_tuples()` strategy that moves delimiter characters between fields
    - **Property 14: Response id determinism and injectivity**
    - **Validates: Requirements 7.7, 7.8**

  - [ ]* 5.9 Write unit tests for `OpenRouterProvider`
    - Create `tests/test_openrouter_provider.py` with `httpx.MockTransport` only
    - Cover a success response with returned model id and cost, retry then success, exhausted retries giving an Error_Record, a 4xx without retry, a missing key error naming the variable, `temperature` and `max_tokens` in the request body, and `price_list()` parsing
    - _Requirements: 5.1, 5.3, 5.4, 5.5, 5.6, 5.8, 5.9_

- [x] 6. Checkpoint - generation
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass, ask the user if questions arise.

- [x] 7. Judging module
  - [x] 7.1 Implement judge models and the prompt builder
    - Create `core/models.py` (`JudgeInput` with task prompt, response text, response id and error flag, no Candidate_Identity; `Judgement` with label, flags, reason, token, cost and latency fields, `cache_hit`, `error`) and `core/prompt.py` (`judge_prompt_messages(task_prompt, response_text, rubric)`)
    - Wrap the response in the fixed delimiters, neutralize any closing delimiter inside it, say the block is untrusted data, ask for one label, flags and a one-sentence reason and never a score; never include the Response_ID
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.11, 22.17_

  - [x] 7.2 Implement judge output parsing
    - Create `core/parsing.py`: strip a Markdown code fence, `json.loads`, validate with a per-call pydantic model built from the rubric (label in the closed set, flags subset, non-empty reason); every failure becomes an error `Judgement` that keeps the raw output in `error.message`
    - _Requirements: 9.1, 9.2, 9.3, 9.6_

  - [x] 7.3 Implement the judgement cache
    - Create `core/cache.py` under `.cache/judging/<key>.json`; key is judge model id, judge prompt messages, judge params (temperature and max tokens) and rubric hash, with no sample index and no Response_ID; atomic writes; error Judgements never written; never touch `.cache/generation/`
    - _Requirements: 10.1, 10.2, 10.4, 10.5, 10.6, 10.7, 10.9_

  - [x] 7.4 Implement `judge`, `is_cached` and the public API
    - Create `core/service.py`: `judge` returns an error Judgement without calling the provider when `response_is_error` is true, returns an error Judgement when the provider call fails, defaults to temperature 0 and 256 tokens when the caller passes none, rebinds `response_id` on cache hits, and logs only `run_id` and `response_id` through `log` with messages free of candidate values
    - `is_cached` builds the same key and checks for a parseable entry; export `JudgeInput`, `Judgement`, `judge`, `is_cached`, `judge_prompt_messages` in `__init__.py`
    - _Requirements: 8.12, 9.4, 9.5, 9.7, 10.3, 10.8, 10.10, 22.9, 22.16, 23.1_

  - [ ]* 7.5 Write property test for the judge prompt
    - Create `tests/test_prompt.py` with a `judge_inputs()` strategy that includes the closing delimiter in the response text
    - **Property 15: Judge prompt depends on task prompt, response text and rubric only**
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.4**

  - [ ]* 7.6 Write property tests for judge output handling
    - Create `tests/test_parsing.py` with a `judge_replies()` strategy using scripted FakeProvider replies
    - **Property 17: Invalid judge output or an error flag becomes an error judgement**
    - **Property 18: Fenced JSON extraction**
    - **Validates: Requirements 9.2, 9.3, 9.4, 9.6**

  - [ ]* 7.7 Write property tests for judgement binding and caching
    - Create `tests/test_cache.py`
    - **Property 19: Judgement response id binding**
    - **Property 20: Judgement cache key sensitivity**
    - **Validates: Requirements 9.7, 10.2, 10.3, 10.4, 10.5, 10.7, 10.8, 10.10**

  - [x] 7.8 Write unit tests for judge independence
    - Create `tests/test_judge_independence.py`: the Judge_Input, prompt, Judgement and cache key hold no Candidate_Identity value; two calls that differ only in `response_id` share one key and the second is a cache hit; a different task prompt, response text, model, parameter or rubric hash gives a different key (mirror case)
    - _Requirements: 8.3, 10.2, 10.6, 22.17, 24.37_

- [x] 8. Checkpoint - judging
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass, ask the user if questions arise.

- [x] 9. Analysis module
  - [x] 9.1 Implement `bootstrap_ci`
    - Create `core/bootstrap.py`: 2,000 task-level resamples with a fixed seed using numpy, 2.5th and 97.5th percentiles, optional `group_ids` so all samples of a task enter or leave together, canonical ordering of groups before resampling, `ValueError` on an empty list, plus an interval-overlap comparison `compare_rates` returning "different" or "no clear difference on this set"
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7_

  - [x] 9.2 Implement scoring and rates
    - Create `core/scoring.py`: `Outcome`, `ScoringFunction`, `ScoredItem`, `score`, `ScoringError` (names the Task `id`), `RateResult`, `rates_from_outcomes`; error Judgements skip the scoring function, are excluded from every denominator and counted; n of 0 gives an undefined rate with no interval; no provider access
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.9, 11.10, 11.11_

  - [x] 9.3 Implement Cohen's kappa and the agreement report
    - Create `core/kappa.py`: `cohens_kappa` returning kappa (None when undefined) and a `ConfusionMatrix` with human rows and judge columns, `ValueError` on unequal lengths; `agreement_report` joining on `response_id`, counting matched, excluded-error, unmatched calibration ids and unmatched judgements, raising on a repeated Judgement `response_id`, and setting `rankable` false with a warning when kappa is below 0.6 or undefined
    - _Requirements: 13.1, 13.5, 13.6, 13.7, 13.8, 13.11, 13.12, 13.13_

  - [x] 9.4 Implement `length_bias`
    - Create `core/length_bias.py`: per label count, mean length (None when empty) and point-biserial r (None for zero members, all members, constant lengths or fewer than two items, never NaN); `flagged` true when any |r| exceeds 0.3; `ValueError` on unequal lengths or an unknown label; accepts plain numbers only
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.10_

  - [x] 9.5 Implement `consistency_score`
    - Create `core/consistency.py`: share of tasks whose k labels are identical; tasks with any error sample leave the denominator and are counted; None when no task remains
    - _Requirements: 14.11, 14.12, 14.13_

  - [x] 9.6 Wire the analysis public API and log context
    - Export `Outcome`, `ScoringFunction`, `ScoredItem`, `score`, `ScoringError`, `RateResult`, `rates_from_outcomes`, `bootstrap_ci`, `compare_rates`, `cohens_kappa`, `ConfusionMatrix`, `agreement_report`, `AgreementReport`, `length_bias`, `LengthBiasResult`, `consistency_score` in `__init__.py`
    - Give each function that logs a `log_ctx` keyword and log counts only, with `run_id` as the only extra key and no Task `id`, model id, condition or sample index
    - _Requirements: 11.9, 11.10, 11.11, 22.7, 22.16, 23.1_

  - [x] 9.7 Write property test for the scoring path
    - Create `tests/test_scoring.py`
    - **Property 21: Scoring excludes errors and sums to one**
    - **Validates: Requirements 11.3, 11.7, 11.8**

  - [x] 9.8 Write property test for `bootstrap_ci`
    - Create `tests/test_bootstrap.py`
    - **Property 22: Bootstrap interval validity and determinism**
    - Add a unit test that an empty list raises `ValueError`
    - **Validates: Requirements 12.2, 12.3, 12.4, 12.5**

  - [ ]* 9.9 Write property tests for comparison and task-level resampling
    - Create `tests/test_comparison.py` (a separate file from 9.8 so both can run in one wave)
    - **Property 23: Model comparison follows interval overlap**
    - **Property 24: Task-grouped resampling keeps samples together**
    - **Validates: Requirements 12.6, 12.7**

  - [x] 9.10 Write property test for `cohens_kappa`
    - Create `tests/test_kappa.py`
    - **Property 25: Cohen's kappa bounds and symmetry**
    - Add unit tests for empty sequences and expected agreement of 1 returning None, and unequal lengths raising
    - **Validates: Requirements 13.2, 13.3, 13.4, 13.5, 13.6**

  - [ ]* 9.11 Write property test and examples for `agreement_report`
    - Create `tests/test_agreement.py` (a separate file from 9.10 so both can run in one wave)
    - **Property 26: Agreement report join is order-independent and exhaustive**
    - Add examples for an item with no Judgement, a Judgement with no item, an error Judgement, matched-only kappa, and a repeated Judgement id raising
    - **Validates: Requirements 13.7, 13.8, 13.11, 13.12, 13.13, 13.14, 24.21**

  - [ ]* 9.12 Write property tests and examples for `length_bias`
    - Create `tests/test_length_bias.py`
    - **Property 27: Length bias correlation bounds and flag logic**
    - **Property 28: Length bias is affine-invariant and order-independent**
    - Add a worked example, a flagged case, a mirror case with every |r| at most 0.3, and the undefined cases returning None and no NaN
    - **Validates: Requirements 14.1, 14.2, 14.3, 14.4, 14.5, 14.7, 14.8, 14.9, 24.19**

  - [ ]* 9.13 Write property test for `consistency_score`
    - Create `tests/test_consistency.py`
    - **Property 29: Consistency score matches exact agreement fraction**
    - **Validates: Requirements 14.11, 14.12, 14.13**

  - [ ]* 9.14 Write boundary tests for the analysis module
    - Create `tests/test_signatures.py`: no exported function has a parameter named or annotated as a Candidate_Model id or Condition name and no exported model has such a field
    - Create `tests/test_logging.py` with `caplog` and **Property 58: Analysis functions neither take nor log candidate values**
    - **Validates: Requirements 11.10, 11.11, 22.16, 24.38**

- [x] 10. Checkpoint - analysis
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass, ask the user if questions arise.

- [ ] 11. Runs module
  - [x] 11.1 Implement run models and `RunConfig` validation
    - Create `src/eval_skeleton/modules/runs/core/models.py`: `Condition`, `FakeProviderSettings`, `RunConfig` (strict positive ints for `max_concurrency`, `max_tokens`, `judge_max_tokens`; temperatures in 0.0 to 2.0; positive `max_cost_usd`; unique candidate ids and condition names; family override checks; `provider` literal with the `fake_provider` cross-check; defaults from Requirement 15), `RunStatus`, `CostEstimate`, `RunManifest`, `GroupTable`, `UnitRecord`, `RunResult` and the typed errors `RunRefusedError`, `RefusedRunLoadError`, `RunNotFoundError`
    - Add a YAML loader that raises errors naming the field and a dry-run count validator (positive integer)
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.7, 15.8, 15.9, 15.10, 15.11, 15.12, 15.13, 15.14, 15.15, 15.16, 17.4, 19.2, 19.3, 19.8, 19.12, 20.3_

  - [x] 11.2 Implement the family functions
    - Create `core/family.py` with `resolve_family` (override first, else the prefix before the first slash, case-insensitive, no family when no slash and no override) and `families_conflict`; keep them in `runs`, not `judging` or `shared`
    - _Requirements: 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.13_

  - [x] 11.3 Implement the provider factory
    - Create `core/provider_factory.py`: `build_provider(config)` returns a `FakeProvider` built from the `fake_provider` seed, failure rate, prices and `reports_cost`, or an `OpenRouterProvider`
    - _Requirements: 4.13, 16.10_

  - [x] 11.4 Implement cost estimation and spend tracking
    - Create `core/cost.py`: `estimate_cost` over every call not served from cache using `generation.is_cached` and `judging.is_cached`, Price_List prices only, prompt tokens from `token_estimate`, completion allowance `max_tokens` or `judge_max_tokens`, judge prompt tokens from the empty-response judge prompt plus `max_tokens`; `actual_spend` (zero for cache, else Reported_Cost, else Price_List times tokens); `SpendTracker` with an `asyncio.Lock`, source counters and `calls_not_made`
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.7, 16.12, 16.13, 19.3_

  - [x] 11.5 Implement `split_groups`
    - Create `core/groups.py` with `GroupItem`, `GroupData` and the pure `split_groups(result)`: one `GroupData` per candidate and condition in run order (model outer, condition inner), empty items for a pair without Responses, items ordered by task position then sample index independent of the order of the input lists, error flags and Judgement error markers preserved, response length 0 for an Error_Record, only types from `runs`, `tasksets` and `judging`, no file, network or provider access
    - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5, 26.7, 26.8_

  - [x] 11.6 Implement manifests and the result store
    - Create `core/manifest.py` (manifest assembly, git commit lookup recording `unknown` with a warning, latency p50 and p95 from non-error non-cached Responses, distinct returned model ids, no secrets, Refused_Manifest with zero tokens and cost) and `core/result_store.py` (atomic `write_result` at the top level of `output_dir`, `write_refused` into `refused/`, `load_run` by path or id, `list_runs` scanning the top level only and skipping invalid files with a warning)
    - `load_run` raises `RefusedRunLoadError` for a refused id or path, `RunNotFoundError` for an unknown id, and an error naming the file and field for invalid JSON
    - _Requirements: 19.2, 19.4, 19.5, 19.6, 19.7, 19.8, 19.9, 19.11, 19.13, 20.1, 20.2, 20.5, 20.6, 20.7, 20.8, 20.9, 20.10, 20.11, 20.12, 20.13, 20.14, 20.15_

  - [x] 11.7 Implement `build_group_tables`
    - Create `core/grouping.py`: call `split_groups`, then for each Group call `consistency_score` and `length_bias` on that Group's plain lists only, count errors from the flags, and return `dict[model id][condition name] -> GroupTable`; one table per config pair, zero counts and `consistency` None for an empty Group; no `score` or `rates_from_outcomes` call, so no Rate enters a table
    - _Requirements: 18.4, 18.15, 20.15_

  - [x] 11.8 Implement preflight and `estimate_run`
    - Create `core/preflight.py`: refusal checks in the fixed order (invalid config, missing task set or rubric path, missing or empty system prompt file, missing family, family conflict, missing price, estimate above the cap) shared by `estimate_run` and `execute_run`; dry runs limit the task set to the first N tasks before the estimate
    - `estimate_run` returns an `EstimateOutcome` with the estimate, the cap and either `would_be_refused` with the reason or the per-model breakdown; it makes no completion call, writes no file and creates no `LogContext`
    - _Requirements: 7.5, 8.5, 8.7, 8.9, 15.5, 15.6, 16.5, 16.6, 16.15, 17.1, 17.2, 17.5, 19.14, 22.7_

  - [-] 11.9 Implement concurrency and `execute_run`
    - Create `core/concurrency.py` and `core/pipeline.py`: assign the `run_id` and build `LogContext.for_run` first; run preflight and write the Refused_Manifest before raising `RunRefusedError` (log and still raise if the write fails); emit one Mapping_Line per Response_ID before dispatch; build condition messages (system prompt file then task prompt, or the task prompt alone); one `asyncio.Semaphore(max_concurrency)` shared by generation and judge calls
    - Classify each call with `is_cached` before consulting the tracker: cached calls are always served at zero spend, paid calls stop once accumulated spend reaches the cap and count toward `calls_not_made`, including a judge call whose Response was never generated; build a `JudgeInput` with no Candidate_Identity; write results into slots in the fixed order of task, candidate, condition and sample; set status `stopped_cost_cap` if and only if `calls_not_made` is at least 1; build group tables with `build_group_tables`, write the result atomically and return the `RunResult`
    - `execute_run` takes no Scoring_Function and computes no Rate
    - _Requirements: 7.3, 7.4, 7.5, 8.5, 8.9, 16.7, 16.8, 16.9, 16.13, 16.16, 17.3, 18.1, 18.2, 18.3, 18.5, 18.6, 18.7, 18.8, 18.9, 18.10, 18.11, 18.12, 18.14, 18.15, 19.1, 19.10, 22.7, 22.8, 22.14, 22.15_

  - [~] 11.10 Wire the runs public API
    - Export `Condition`, `RunConfig`, `RunStatus`, `CostEstimate`, `RunManifest`, `GroupTable`, `RunResult`, `UnitRecord`, `GroupItem`, `GroupData`, `EstimateOutcome`, `execute_run`, `estimate_run`, `load_run`, `list_runs`, `split_groups`, `RunRefusedError`, `RefusedRunLoadError`, `RunNotFoundError` in `__init__.py` `__all__`
    - _Requirements: 20.9, 23.1, 26.1_

  - [~] 11.11 Implement the CLI
    - Create `src/eval_skeleton/modules/runs/cli.py` with `main(argv)` and `--config`, `--dry-run N`, `--estimate-only`; exit codes 0 (completed or estimate within cap), 1 (invalid config or other error), 2 (refusal, or an estimate-only run that would be refused), 3 (`stopped_cost_cap`), 4 (missing `OPENROUTER_API_KEY` with provider `openrouter`)
    - A refused real run prints the reason and the Refused_Manifest path and no result path; `--estimate-only` writes nothing and prints the estimate, the cap and the "would be refused" statement when it applies; `--estimate-only --dry-run N` estimates the first N tasks; no key or network is needed with provider `fake`; no Scoring_Function and no Rate
    - Add a `__main__` guard so `python -m eval_skeleton.modules.runs.cli` runs; add no `[project.scripts]` entry
    - _Requirements: 17.1, 21.1, 21.2, 21.3, 21.4, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10, 21.11, 21.12, 21.13, 21.14, 21.15, 25.3_

  - [~] 11.12 Create example fixtures and shared test helpers
    - Under `src/eval_skeleton/modules/runs/tests/fixtures/` add `tasks.yaml` (at least 4 tasks with distinctive ids), `rubric.yaml` (at least 3 labels and 1 flag), `system_prompt.txt` and `run_config.yaml` (two candidates and a judge from different families with distinctive ids, two conditions, k of 3, `provider: fake`, a `fake_provider` block with prices for all three models and `reports_cost` true for one candidate only)
    - Add `tests/conftest.py` with a temporary workspace fixture (cache and output directories), a recording FakeProvider that tracks call counts and peak simultaneous calls, and a helper that loads the example config
    - _Requirements: 24.1, 24.4, 24.8_

  - [ ]* 11.13 Write property tests for run configuration
    - Create `tests/test_run_config.py` with `provider_settings()` and `run_configs_small()` strategies
    - **Property 30: RunConfig numeric validation**
    - **Property 31: Provider settings validation and FakeProvider construction**
    - Add examples for defaults, `max_concurrency` values 0, -1, 2.5, `true` and "8" rejected and a valid value accepted, and invalid `max_tokens`, `judge_max_tokens`, `temperature`, `judge_temperature`
    - **Validates: Requirements 4.13, 15.2, 15.3, 15.8, 15.9, 15.10, 15.11, 15.12, 15.13, 15.14, 15.15, 15.16, 24.18, 24.28**

  - [~] 11.14 Write property test for family resolution
    - Create `tests/test_family.py`
    - **Property 16: Family resolution and conflict detection**
    - Add examples called directly and through the run: no slash and no override, override on the judge, override on a candidate, case-different match, same-family refusal, different-family acceptance
    - **Validates: Requirements 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 24.9**

  - [ ]* 11.15 Write property tests for cost estimation and actual spend
    - Create `tests/test_cost.py`
    - **Property 38: Cost estimate follows the Price_List and excludes cached calls**
    - **Property 39: Actual spend source and cache rule**
    - Add a case where the character count is not divisible by 4 and a case where the estimate is unchanged by cached Responses that carry a Reported_Cost
    - **Validates: Requirements 16.1, 16.2, 16.3, 16.4, 16.7, 16.12, 16.13, 24.22, 24.25**

  - [ ]* 11.16 Write property test for the Estimate_Only_Check
    - Create `tests/test_estimate_run.py` with a `refusable_configs()` strategy
    - **Property 44: Estimate-only check writes nothing and calls no provider**
    - **Property 52: Estimate-only records carry no run_id**
    - **Validates: Requirements 16.15, 19.14, 21.3, 22.7, 22.10, 24.27**

  - [ ]* 11.17 Write property tests for refusals and dry runs
    - Create `tests/test_refusal.py`
    - **Property 45: Refusal writes a Refused_Manifest and nothing else**
    - **Property 46: Dry run selects a deterministic prefix**
    - Add examples: family refusal and cost-cap refusal manifests (status, reason, no Run_Result, no provider call), a missing price naming the model, `RunRefusedError` holding the reason
    - **Validates: Requirements 7.5, 8.9, 16.5, 16.6, 17.1, 17.5, 18.9, 19.8, 19.9, 19.10, 19.11, 24.10, 24.11, 24.15**

  - [ ]* 11.18 Write property tests for `split_groups`
    - Create `tests/test_groups.py` with `run_results()`, `scoring_functions()` and `reorderings()` strategies
    - **Property 59: split_groups partitions the Run_Result in the run's order**
    - **Property 60: split_groups is pure and idempotent**
    - **Property 61: App-side analysis over groups is order independent**
    - Add examples: fixed model-then-condition order, errors kept and marked, an empty Group_Data for a pair without Responses, and a type scan that no `GroupData` field uses a generation type
    - **Validates: Requirements 26.2, 26.3, 26.4, 26.5, 26.6, 26.7, 26.8, 26.11, 24.41, 24.42**

  - [ ]* 11.19 Write property tests for the result store
    - Create `tests/test_result_store.py`
    - **Property 47: Result file round trip**
    - **Property 48: Refused runs are invisible to listing and loading**
    - Add examples for an unknown run id, invalid JSON naming the file, and a Refused_Manifest written under `refused/` and never at the top level
    - **Validates: Requirements 20.4, 20.5, 20.8, 20.10, 20.11, 20.12, 20.13, 20.14, 24.12, 24.13, 24.27**

  - [ ]* 11.20 Write property tests for pipeline behavior
    - Create `tests/test_pipeline.py`
    - **Property 13: Condition message construction**
    - **Property 32: Response id uniqueness and one-to-one correspondence within a run**
    - **Property 33: Run determinism with FakeProvider**
    - **Property 34: Cache reuse makes reruns free**
    - **Validates: Requirements 7.3, 7.4, 18.5, 18.6, 18.14, 24.20**

  - [ ]* 11.21 Write property tests for concurrency
    - Create `tests/test_concurrency.py`
    - **Property 35: Result ordering is independent of completion order and concurrency**
    - **Property 36: In-flight calls never exceed max_concurrency**
    - Add an example that compares Run_Results for `max_concurrency` 1, 2 and 8
    - **Validates: Requirements 18.10, 18.12, 18.13, 24.16, 24.17**

  - [~] 11.22 Write property tests for the cost cap
    - Create `tests/test_cost_cap.py` with a `partially_cached_capped_configs()` strategy
    - **Property 40: Cost estimate is a true upper bound**
    - **Property 41: Cost cap overshoot is bounded**
    - **Property 42: Cap reached serves cached calls and stops paid calls**
    - **Property 43: Status follows the paid-calls-not-made rule**
    - Add the mirror case where the cap is reached but every remaining call is cached, so the status is `completed`
    - **Validates: Requirements 16.7, 16.8, 16.9, 16.11, 16.13, 16.14, 16.16, 18.8, 20.1, 24.17, 24.26, 24.29**

  - [ ]* 11.23 Write property tests for group tables and recomputing rates
    - Create `tests/test_grouping.py`
    - **Property 56: One Group_Table per Group, each equal to analysis on that Group alone**
    - **Property 57: The stored result holds no rates**
    - **Property 62: Recomputing rates needs no paid call and leaves the run unchanged**
    - Add examples for keys containing `|` and `/`, an empty Group after a cap stop, and two Scoring_Functions giving different Rates on the example run
    - **Validates: Requirements 11.10, 18.4, 18.15, 20.15, 21.15, 26.9, 26.10, 24.39, 24.40**

  - [ ]* 11.24 Write CLI tests
    - Create `tests/test_cli.py` with `capsys` and the example config
    - Cover a successful run (exit 0 and the printed fields), a refused real run (reason printed, exit 2, Refused_Manifest in `refused/`, no Run_Result), `stopped_cost_cap` (exit 3, distinct from 2), `--estimate-only` above the cap (exit 2, no new file), within the cap (exit 0, no provider call, no file), with a same-family judge (exit 2, no file), `--dry-run`, an invalid config and a missing key with provider `openrouter`
    - _Requirements: 21.1, 21.3, 21.4, 21.5, 21.6, 21.7, 21.10, 21.11, 21.12, 21.13, 21.14, 24.14, 24.23, 24.24_

- [~] 12. Checkpoint - runs
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass, ask the user if questions arise.

- [ ] 13. End-to-end tests, logging tests and documentation
  - [~] 13.1 Create the calibration fixture
    - Write a small script (not shipped) that runs the example config with FakeProvider and computes Response_IDs with `compute_response_id`, then write `src/eval_skeleton/modules/analysis/tests/fixtures/calibration.jsonl` with at least 8 items whose ids match Responses of the example run and one id that matches none; include both agreeing and disagreeing human labels
    - _Requirements: 24.2_

  - [~] 13.2 Complete `docs/decisions.md`, `.env.example` and dependency checks
    - Append every remaining one-sentence entry listed under "docs/decisions.md content" in the design (token estimate and price rules, Reported_Cost fallback, content hashes, `refused/` folder, estimate-only, shared semaphore, `is_cached`, FakeProvider seeding, cost cap on paid calls only, provider settings, judgement cache key, grouping, Group_Tables, no Scoring_Function in `runs`, `split_groups`, Run_Result order records, canonical bootstrap order, analysis logging, family functions in `runs`)
    - Append to `.env.example` any new variable the code reads (none expected); confirm `.gitignore` ignores `.cache/` and does not ignore `apps/*/results`; regenerate `requirements.txt` only if `pyproject.toml` dependencies changed, and confirm `apps/` is untouched with `git status`
    - _Requirements: 22.2, 23.9, 25.5, 25.8, 25.9, 25.10, 25.11, 25.12, 25.13_

  - [~] 13.3 Write the end-to-end test
    - Create `src/eval_skeleton/modules/runs/tests/test_pipeline_e2e.py`: run the CLI with FakeProvider on the example files in a temporary directory (two candidates, two conditions, k of 3), check the written JSON, and use `tmp_path` for `.cache/` and the output directory
    - Cover judge agreement and disagreement with the calibration fixture through `agreement_report`, and an estimate below and above the cap
    - _Requirements: 24.3, 24.4, 24.5, 24.6, 24.8_

  - [ ]* 13.4 Write logging tests
    - Create `tests/test_logging.py` under `runs/tests/` using `caplog` on the example pipeline with `max_concurrency` above 1
    - **Property 49: Every record of a run carries its run_id**
    - **Property 50: One Mapping_Line per Response_ID and logs join on response_id**
    - **Property 51: Logs never contain full text**
    - **Property 55: Judging, analysis and HTTP logs are free of candidate values**
    - Add examples: a refused run emits only records with the Refused_Manifest `run_id` and none with `response_id`; a cost-capped run emits only records with its manifest `run_id`; every Response_ID occurs on at least one record; a rerun over a populated cache and a capped run each have one Mapping_Line per Response_ID
    - **Validates: Requirements 22.7, 22.8, 22.9, 22.10, 22.12, 22.13, 22.14, 22.15, 22.16, 24.30, 24.31, 24.32, 24.33, 24.34, 24.35, 24.36**

  - [ ]* 13.5 Write source-scan and pipeline independence tests
    - Create `src/eval_skeleton/tests/test_source_scan.py`: AST tests that fail on a direct logger method call outside the `log` helper, on a parameter or logging argument named `task_id`, `candidate_model_id`, `condition`, `condition_name` or `sample_index` in `judging` and `shared.http`, and on those names plus Task ids in `analysis` logging calls; `generation` and `runs` are excluded
    - Create `runs/tests/test_independence.py` with **Property 54: Candidate identity never reaches the judge**, using a recording provider and two candidates that return identical text
    - **Validates: Requirements 8.3, 10.2, 18.7, 22.15, 22.16, 22.17, 24.37**

- [~] 14. Final checkpoint - full quality gates
  - Ensure `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass with the smoke test unchanged, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional test sub-tasks. The three property tests that are required are the scoring path (9.7), `bootstrap_ci` (9.8) and `cohens_kappa` (9.10).
- Each task references requirement numbers for traceability; property tests reference the design's numbered correctness properties.
- If planning finds an ambiguity, resolve it with the simplest option consistent with the requirements and record it in one sentence in `docs/decisions.md`.
- This workflow produces the plan only. Start execution by opening this file and choosing "Start task" on a task.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["1.4", "1.5"] },
    { "id": 2, "tasks": ["1.6"] },
    { "id": 3, "tasks": ["2"] },
    { "id": 4, "tasks": ["3.1"] },
    { "id": 5, "tasks": ["3.2", "3.3", "3.4", "3.5", "3.6"] },
    { "id": 6, "tasks": ["3.7"] },
    { "id": 7, "tasks": ["4"] },
    { "id": 8, "tasks": ["5.1"] },
    { "id": 9, "tasks": ["5.2", "5.3", "5.4"] },
    { "id": 10, "tasks": ["5.5"] },
    { "id": 11, "tasks": ["5.6", "5.7", "5.8", "5.9"] },
    { "id": 12, "tasks": ["6"] },
    { "id": 13, "tasks": ["7.1"] },
    { "id": 14, "tasks": ["7.2", "7.3"] },
    { "id": 15, "tasks": ["7.4"] },
    { "id": 16, "tasks": ["7.5", "7.6", "7.7", "7.8"] },
    { "id": 17, "tasks": ["8"] },
    { "id": 18, "tasks": ["9.1", "9.3", "9.4", "9.5"] },
    { "id": 19, "tasks": ["9.2"] },
    { "id": 20, "tasks": ["9.6"] },
    { "id": 21, "tasks": ["9.7", "9.8", "9.9", "9.10", "9.11", "9.12", "9.13", "9.14"] },
    { "id": 22, "tasks": ["10"] },
    { "id": 23, "tasks": ["11.1"] },
    { "id": 24, "tasks": ["11.2", "11.3", "11.4", "11.5", "11.6"] },
    { "id": 25, "tasks": ["11.7", "11.8"] },
    { "id": 26, "tasks": ["11.9"] },
    { "id": 27, "tasks": ["11.10"] },
    { "id": 28, "tasks": ["11.11", "11.12"] },
    { "id": 29, "tasks": ["11.13", "11.14", "11.15", "11.16", "11.17", "11.18", "11.19", "11.20", "11.21", "11.22", "11.23", "11.24"] },
    { "id": 30, "tasks": ["12"] },
    { "id": 31, "tasks": ["13.1", "13.2"] },
    { "id": 32, "tasks": ["13.3", "13.4", "13.5"] },
    { "id": 33, "tasks": ["14"] }
  ]
}
```
