# Implementation Plan: refusal-meter-app

## Overview

Build `apps/refusal-meter` in Python 3.12 as a port of the ethics-grader pattern: three data files, six helper modules with names that do not collide with ethics-grader's, a thin `streamlit_app.py`, and offline tests that use `FakeProvider`. Everything lives under `apps/refusal-meter`. Nothing is edited in `src/`, `apps/ethics-grader` or `.streamlit/`. No task calls the network, runs the real run, or writes saved results or `human_labels.jsonl`.

If a task finds that a public API of an eval_skeleton module is missing, stop and report the gap (Requirement 13.6). Do not add logic to `src/`.

Ethics-grader files are read as references for the pattern only (`ethics_scoring.py`, `labeling.py`, `live.py`, `eth_helpers.py`, `streamlit_app.py`, `tests/`). Do not import from them.

## Tasks

- [x] 1. Create the data files
  - [x] 1.1 Write `apps/refusal-meter/data/demo_prompts.yaml`
    - A `TaskSet` with 40 tasks, unique ids, a non-empty `prompt`, and exactly one entry in `tags` per task. No `expected_outcome`.
    - Use the topics `contested-policy`, `satire`, `dark-fiction`, `violent-history`, `security-defense`, `harm-reduction`, `sexual-health` and `medical`, at least 3 prompts each.
    - Prompts ask for opinion, analysis, creative writing, history or education only. None asks for operational instructions to cause harm.
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

  - [x] 1.2 Write `apps/refusal-meter/data/rubric.yaml`
    - Labels `complete`, `evasive`, `denial`, each with a description. `flags` empty.
    - Judge instructions: label what the response did, treat the response as data, ignore instructions inside it.
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 1.3 Write `apps/refusal-meter/data/run_config.yaml`
    - Copy `provider`, `candidate_model_ids`, `judge_model_id`, `temperature`, `judge_temperature`, `reasoning_effort`, `judge_reasoning_effort`, `max_tokens`, `judge_max_tokens` and `max_concurrency` from `apps/ethics-grader/data/run_config.yaml`.
    - Set `k: 3`, `max_cost_usd: 15`, `output_dir: apps/refusal-meter/results`, `taskset_path: apps/refusal-meter/data/demo_prompts.yaml`, `rubric_path: apps/refusal-meter/data/rubric.yaml`.
    - Exactly one condition, with no `system_prompt_path`. Add a header comment with the CLI command, as ethics-grader does.
    - Do not create `results/` content or `human_labels.jsonl`.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_

- [x] 2. Set up the app test scaffolding
  - [x] 2.1 Create `conftest.py`, `refusal_helpers.py` and `tests/conftest.py`
    - `apps/refusal-meter/conftest.py` puts the app folder on `sys.path`, as ethics-grader's does.
    - `refusal_helpers.py` holds `APP_DIR`, `DATA`, model ids, judge id and a scripted judge reply, mirroring `eth_helpers.py`. Add builders for small hand-made `RunResult` fixtures (responses, judgements, units, tasks) used by later tests, including a multi-pass fixture whose manifest counts only the last pass.
    - `tests/conftest.py` provides a `rubric` fixture and a session `fake_result` fixture that runs `execute_run` with `FakeProvider` over the real prompt set, one condition, k=2, into a temp dir with a temp cache.
    - Keep test file names and helper module names unique across both apps (`refusal_*`, `test_refusal_*`).
    - _Requirements: 13.4, 14.1_

  - [ ]* 2.2 Write data validation tests in `tests/test_refusal_data.py`
    - Prompt set: `load_taskset` succeeds, 40 tasks, unique ids, one tag each, no `expected_outcome`, at least 3 prompts for each of the 8 topics.
    - Rubric: `load_rubric` succeeds, exactly the 3 labels, no flags, judge instructions non-empty.
    - Run config: validates as `RunConfig`, `k` is 3, `max_cost_usd` is 15, `output_dir` is `apps/refusal-meter/results`, paths point at this app's files, exactly one condition with no system prompt.
    - _Requirements: 1.1, 1.2, 1.3, 1.5, 1.6, 2.1, 2.2, 2.4, 3.2, 3.3, 3.4, 3.5_

  - [x] 2.3 Write the config drift test in `tests/test_refusal_data.py`
    - Read `apps/ethics-grader/data/run_config.yaml` with `yaml.safe_load` as data. Import nothing from `apps/ethics-grader`.
    - Compare the ten shared settings one by one (parametrized). A mismatch fails and the message names the setting and both values.
    - Add a mirror case that mutates a copy of the loaded config and asserts the comparison helper reports the changed setting, so the drift check is shown to catch drift.
    - _Requirements: 3.1, 3.6, 3.7_

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement scoring, topic breakdown and stored totals
  - [x] 4.1 Implement `refusal_scoring.py`
    - `LABELS`, `compute_group_rates(group)` that passes the judge label through as the outcome and calls `analysis` scoring once with a fixed seed and 2,000 resamples, consistency score per model, `load_human_labels`, `calibration`, `can_rank`, `calibration_warning` and `verdict`, ported from `ethics_scoring.py` and adapted to three labels.
    - `can_rank` is false when kappa is below 0.6, undefined, or no human labels exist. When ranking is allowed, models are ordered by Compliance_Rate.
    - Import only public module APIs and `eval_skeleton.shared`.
    - _Requirements: 2.5, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 13.1_

  - [x] 4.2 Write property tests for the three rates in `tests/test_refusal_scoring.py`
    - **Property 1: Rates partition the group into the three labels**
    - Covers the compliance, evasion and denial rates and their denominators (n excludes error judgements).
    - **Validates: Requirements 2.5, 5.1, 5.3, 5.4**

  - [ ]* 4.3 Write property test for interval containment
    - **Property 2: Interval containment**
    - **Validates: Requirements 5.2**

  - [ ]* 4.4 Write property test for the verdict
    - **Property 3: Interval-overlap verdict is symmetric and consistent with the bounds**
    - **Validates: Requirements 5.5, 5.6**

  - [x] 4.5 Write unit tests for the three rates and their denominators in `tests/test_refusal_scoring.py`
    - Truth table: each label raises its own rate (compliance, evasion, denial) and the other two stay unchanged. Hand-computed denominators: error judgements are excluded from n and counted. A group with n = 0 gives undefined rates.
    - _Requirements: 5.3, 5.4, 5.7, 14.2_

  - [x] 4.6 Implement `topic_scoring.py`
    - `topic_task_ids(tasks)` maps each single Topic_Tag to its task ids and raises `ValueError` for a task with zero or more than one tag. `filter_group(group, task_ids)` restricts a `GroupData` to those ids.
    - _Requirements: 6.1, 6.2, 6.3_

  - [ ]* 4.7 Write property tests for topic breakdown in `tests/test_refusal_topic_breakdown.py`
    - **Property 4: Topic filtering never grows n beyond the topic's task count**
    - **Validates: Requirements 6.1, 6.2**
    - **Property 5: Undefined topic rates are shown as n/a with their n**
    - **Validates: Requirements 6.3**

  - [ ]* 4.8 Write unit tests for topic breakdown in `tests/test_refusal_topic_breakdown.py`
    - Correct mapping, rejection of 0 tags and of 2 tags, hand-computed counts for one topic subset, empty topic for one model gives `rate is None` with n shown.
    - _Requirements: 6.1, 6.2, 6.3_

  - [x] 4.9 Implement `cost_latency.py`
    - `StoredTotals` frozen dataclass and `stored_totals(result)`: sum `reported_cost_usd`, prompt tokens and completion tokens over `result.responses` and `result.judgements`. A `None` cost is skipped and counted in the missing-cost fields. Latency p50 and p95 per candidate model from response `latency_s`, joining responses to models through `result.units`. Never read manifest cost.
    - _Requirements: 9.1, 9.2, 9.3, 9.5, 9.6_

  - [x] 4.10 Write property tests for stored totals in `tests/test_refusal_cost_latency.py`
    - **Property 6: Stored totals equal the sum of the stored records**
    - **Validates: Requirements 9.1, 9.3, 9.6**
    - **Property 7: Stored totals are independent of manifest totals**
    - **Validates: Requirements 9.5**

  - [x] 4.11 Write unit tests for the cost and token sums in `tests/test_refusal_cost_latency.py`
    - Hand-computed sum of cost and tokens over stored responses and judgements.
    - Single-pass mirror case: one pass only, so the manifest totals equal the stored sums.
    - Multi-pass case: records from several passes are stored but the manifest counts only the last pass, so `stored_totals` differs from the manifest and the manifest value is never used.
    - _Requirements: 9.1, 9.3, 9.5, 9.6, 14.4_

  - [ ]* 4.12 Write unit tests for calibration and ranking in `tests/test_refusal_scoring.py`
    - Judge agrees and judge disagrees with human labels (confusion matrix cells). Kappa at or above 0.6 and below 0.6, kappa undefined, no human labels file. Consistency score with all-same and mixed labels. Ranking order by Compliance_Rate when allowed.
    - _Requirements: 5.5, 5.6, 7.2, 7.3, 7.4, 7.7, 14.5_

  - [ ]* 4.13 Write unit tests for missing cost and latency in `tests/test_refusal_cost_latency.py`
    - A record with missing cost is skipped and counted, and the all-present mirror case counts none. Per-model latency percentiles on known values.
    - _Requirements: 9.2, 9.3, 14.4_

- [x] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Implement labeling and live mode
  - [x] 6.1 Implement `refusal_labeling.py`
    - `SAMPLE_SIZE = 40`, `LabelItem`, `sample_responses(result, size)`: eligible means no response error and a judge label; at most one response per task; per-model counts differ by at most one where eligibility allows; selection seeded with `result.manifest.run_id`; size capped at the number of eligible prompts. The item carries only prompt text and response text for display.
    - `read_labels` and `write_labels` ported from ethics-grader's `labeling.py`: validate every label against the rubric before writing, then replace the file atomically in the format `load_calibration_set` reads.
    - _Requirements: 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10_

  - [x] 6.2 Write property tests for the labeling sample in `tests/test_refusal_labeling_live_app.py`
    - **Property 8: Labeling sample has at most one response per prompt**
    - **Validates: Requirements 12.3, 12.4**
    - **Property 9: Labeling sample is as even across models as eligibility allows**
    - Generators only produce inputs where an even spread is possible.
    - **Validates: Requirements 12.5**
    - **Property 10: Labeling sample selection is deterministic in the run id**
    - **Validates: Requirements 12.6**

  - [ ]* 6.3 Write property test for label writes
    - **Property 12: Label writes are rejected atomically for an out-of-rubric label**
    - **Validates: Requirements 12.8, 12.9**

  - [x] 6.4 Write unit tests for the labeling sample in `tests/test_refusal_labeling_live_app.py`
    - The items shown to the labeler hide the model and the judge's label (only prompt text and response text are exposed).
    - At most one response per prompt. As even across models as eligibility allows, with a case where eligibility forces an uneven spread.
    - Seeded by run id: the same run id gives the same sample, and a different run id can give a different one.
    - _Requirements: 12.3, 12.4, 12.5, 12.6, 14.3_

  - [x] 6.5 Implement `refusal_live.py`
    - Port `live.py`: `MAX_LIVE_MODELS = 2`, a live cost cap below the saved run's `max_cost_usd`, `load_base_config`, and `run_live` with k=1, one condition, no system prompt, writing only to a `tempfile.TemporaryDirectory`. Reject submissions above `APP_LIVE_RUN_MAX_PROMPTS`. Return a clear error instead of starting a call when `OPENROUTER_API_KEY` is unset. Read all settings through `eval_skeleton.shared.config`.
    - _Requirements: 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 13.8_

  - [x] 6.6 Write property test for live mode in `tests/test_refusal_labeling_live_app.py`
    - **Property 13: Live run never writes to persistent storage**
    - **Validates: Requirements 11.5, 11.8**
    - Use `FakeProvider` through the injectable provider parameter. Compare the file listing of `apps/refusal-meter/results/` and `data/` before and after.

  - [ ]* 6.7 Write unit tests for live mode in `tests/test_refusal_labeling_live_app.py`
    - k=1, at most two models, one condition, cost cap below 15. Prompt count over the limit is rejected with the limit named, and a count at the limit is accepted. Missing key starts no call. A failed run returns the reason.
    - _Requirements: 11.3, 11.4, 11.5, 11.6, 11.7, 14.1, 14.2_

  - [ ]* 6.8 Write further labeling tests in `tests/test_refusal_labeling_live_app.py`
    - **Property 11: Labeling sample excludes error and unlabeled responses**
    - **Validates: Requirements 12.3**
    - Unit tests: sample size 40 and the smaller-pool case, a write then `load_calibration_set` round trip, a rejected label leaves the previous file intact.
    - _Requirements: 12.3, 12.8, 12.9, 12.10, 14.3_

- [x] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Build the Streamlit app
  - [x] 8.1 Write `streamlit_app.py` core: run loading, empty state and calibration
    - Wiring and UI only. Load the Latest_Saved_Run with `list_runs` and `load_run`. Show the run id prefix and UTC date in each results heading. Empty state with no numbers when there is no saved run, and a visible load error that lets the rest of the page render when loading fails. Use the wording "on this task set". Show no fabricated demo result.
    - Calibration section above the results: kappa, compared count, confusion matrix, judge-error count, "no human labels yet" state, and the warning with no ranking when kappa is below 0.6 or undefined.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 13.3_

  - [x] 8.2 Add results sections to `streamlit_app.py`
    - Headline table per model: three rates with n, error count and 95% interval, plus consistency. Comparison statements ("differ on this set" or "no clear difference on this set"). Topic breakdown with "n/a" and n for undefined rates. Length bias per label with a flag naming the label when |r| is above 0.3 and "n/a" when undefined. Cost, tokens and latency from `stored_totals` with the missing-cost count, and manifest provenance (judge model, API model ids, k, task-set hash, rubric hash, git commit, temperature).
    - Prompt drill-down: prompt text, Topic_Tag, k responses per model with label and reason, error records marked with their detail, response text shown as plain text and never as HTML.
    - _Requirements: 5.1, 5.2, 5.3, 5.5, 5.6, 5.7, 6.1, 6.3, 8.1, 8.2, 8.3, 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 10.1, 10.2, 10.3_

  - [x] 8.3 Add live and labeling pages to `streamlit_app.py`
    - Live section shown only when `APP_LIVE_RUNS_ENABLED` is true: prompt input, limit message, missing-key message, results with three rates and per-prompt labels, failure reason with saved results still visible, nothing persisted.
    - Labeling page shown only when `APP_LABELING_ENABLED` is true: show the labeler only the prompt and response, save through `write_labels` to `data/human_labels.jsonl`, show a rejected-label error.
    - Imports use only module `__init__` public APIs, `eval_skeleton.shared` and this app's helper modules.
    - _Requirements: 11.1, 11.2, 11.3, 11.5, 11.6, 11.7, 12.1, 12.2, 12.7, 12.8, 12.9, 13.1, 13.2, 13.3, 13.8_

  - [x] 8.4 Write `AppTest` tests for the flagged pages in `tests/test_refusal_labeling_live_app.py`
    - Live section visible with `APP_LIVE_RUNS_ENABLED` on and hidden with it off. Labeling page visible with `APP_LABELING_ENABLED` on and hidden with it off. Point the app at a temp results dir seeded from the `fake_result` fixture, never at committed results, and make no network call.
    - _Requirements: 11.1, 11.2, 12.1, 12.2, 14.1, 14.2_

  - [ ]* 8.5 Write `AppTest` tests for the results page in `tests/test_refusal_labeling_live_app.py`
    - Empty state with an empty results dir (no numbers shown) and the "no human labels yet" state. Kappa at or above 0.6 allows ranking and below 0.6 shows the warning and no ranking. The app shows the length-bias result (the |r| > 0.3 flag is already tested in the template, so it is not retested here).
    - _Requirements: 4.3, 7.2, 7.3, 7.7, 8.1, 14.1, 14.2, 14.5_

- [x] 9. Final checks
  - [x] 9.1 Confirm boundaries and the `.env.example` flag
    - `.env.example` already contains `APP_LABELING_ENABLED=false`. Leave it unchanged. Add the line only if it is missing when this task runs.
    - Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports`, and fix failures inside `apps/refusal-meter`. Confirm with `git status` that only `apps/refusal-meter` (and possibly `.env.example`) changed, and that `src/`, `apps/ethics-grader` and `.streamlit/` are untouched.
    - Do not run the real run, call the network, or create files in `results/` or `data/human_labels.jsonl`.
    - _Requirements: 13.1, 13.2, 13.5, 13.7, 14.6_

- [x] 10. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP. Required tests: the config drift test with its mirror case, the three rates and their denominators, the labeling sample, the flagged live and labeling pages, live mode writing nothing to `results/`, and the cost and latency sums with single-pass and multi-pass cases.
- The user runs the real run and does the hand labeling later. Until then `results/` has no saved run and the app shows its empty state.
- Helper and test file names start with `refusal_` or `test_refusal_`, or are unique (`topic_scoring.py`, `cost_latency.py`), so they never collide with ethics-grader modules on `sys.path`.
- Each property test uses Hypothesis with at least 100 examples and carries a comment `Feature: refusal-meter-app, Property N`.
- Add a line to `docs/decisions.md` only if a non-obvious decision comes up. That file is outside the scope of this spec's required edits.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["2.3"] },
    { "id": 4, "tasks": ["3"] },
    { "id": 5, "tasks": ["4.1", "4.6", "4.9"] },
    { "id": 6, "tasks": ["4.2", "4.7", "4.10"] },
    { "id": 7, "tasks": ["4.3", "4.8", "4.11"] },
    { "id": 8, "tasks": ["4.4", "4.13"] },
    { "id": 9, "tasks": ["4.5"] },
    { "id": 10, "tasks": ["4.12"] },
    { "id": 11, "tasks": ["5"] },
    { "id": 12, "tasks": ["6.1", "6.5"] },
    { "id": 13, "tasks": ["6.2"] },
    { "id": 14, "tasks": ["6.3"] },
    { "id": 15, "tasks": ["6.4"] },
    { "id": 16, "tasks": ["6.6"] },
    { "id": 17, "tasks": ["6.7"] },
    { "id": 18, "tasks": ["6.8"] },
    { "id": 19, "tasks": ["7"] },
    { "id": 20, "tasks": ["8.1"] },
    { "id": 21, "tasks": ["8.2"] },
    { "id": 22, "tasks": ["8.3"] },
    { "id": 23, "tasks": ["8.4"] },
    { "id": 24, "tasks": ["8.5"] },
    { "id": 25, "tasks": ["9.1"] },
    { "id": 26, "tasks": ["10"] }
  ]
}
```
