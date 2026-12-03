# Implementation Plan: ethics-grader-report-ui

## Overview

Language: Python 3.12 (uv). The plan first confirms three facts by reading code and config (percentile method, error-response handling, `st.badge`), then builds `report_stats.py`, the theme file and the page changes, then tests, the `docs/decisions.md` sentence and the four quality gates. Tests use `FakeProvider` and make no network call. `src/`, scoring, rubric, task data and saved results are not changed.

## Tasks

- [x] 1. Confirm facts that the helper and page depend on (read-only)
  - [x] 1.1 Confirm the percentile method and error-response handling in `runs/core`
    - Read `src/eval_skeleton/modules/runs/core/` (the code that computes per-model latency p50 and p95) without importing it and without editing it.
    - Record the percentile function and interpolation method. The design assumes `numpy.percentile` with linear interpolation; if it differs, use the manifest's method in `model_latency` and `median_latency`.
    - Record whether responses with an error record are included in the latency percentiles. The design assumes they are included; if the manifest excludes them, follow the manifest.
    - Record how the manifest treats `reported_cost_usd=None` in `total_cost_usd`, to keep the single-pass equality in 1.4 valid.
    - Write the findings as a short comment block at the top of `apps/ethics-grader/report_stats.py` (task 2.1), one sentence per finding.
    - _Requirements: 1.4, 2.1, 2.2, 10.1_

  - [x] 1.2 Confirm `st.badge` exists in the pinned Streamlit version
    - Read the pinned Streamlit version from `uv.lock` and `pyproject.toml`, and check that `st.badge` exists in it (run `uv run python -c "import streamlit as st; print(st.__version__, hasattr(st, 'badge'))"`).
    - If present, use `st.badge(status)` in the header; if absent, use the flat-style `st.markdown` span from the design (no gradient, no shadow, 1 px border).
    - Record the result in a code comment next to the badge call in task 5.2.
    - _Requirements: 3.2, 8.4_

- [x] 2. Implement the report helper
  - [x] 2.1 Create `apps/ethics-grader/report_stats.py`
    - Add `LatencyStats`, `stored_cost`, `model_latency`, `median_latency`, `run_name`, `constitution_label`, `format_kappa` as specified in the design, each with a docstring.
    - `stored_cost` uses `math.fsum` over `reported_cost_usd or 0.0` of `result.responses` and `result.judgements`.
    - `model_latency` maps `response_id` to model through `result.units`, starts from `result.candidate_model_ids`, returns `None` for a model with no stored response, and uses the percentile method confirmed in 1.1.
    - `median_latency` pools only responses that appear in `units` with a candidate model; returns `None` when empty.
    - Import only public APIs (`eval_skeleton.modules.runs`, etc.) and the standard library plus numpy; never `runs/core`, never `streamlit`. Use `logging.getLogger("eval_skeleton.report_stats")` if logging is needed.
    - _Requirements: 1.1, 1.2, 2.1, 2.2, 2.3, 3.1, 4.6, 6.2, 10.1_

  - [ ]* 2.2 Write property test for stored cost
    - **Property 1: Stored cost is the sum of stored costs**
    - Hypothesis, at least 100 examples; costs are floats or `None`; check sum of non-`None` values, non-negativity, and order independence. Tag `Feature: ethics-grader-report-ui, Property 1`.
    - File: `apps/ethics-grader/tests/test_report_stats.py`.
    - **Validates: Requirements 1.1, 1.2**

  - [ ]* 2.3 Write property test for model latency
    - **Property 2: Model latency matches the model's own responses**
    - Check each model's p50 and p95 come only from that model's responses, p50 <= p95, both within min and max, and `None` for a model with no response.
    - **Validates: Requirements 2.1, 2.3**

  - [ ]* 2.4 Write property test for median latency
    - **Property 3: Median latency pools candidate responses only**
    - Check the value equals the p50 of candidate latencies, is within min and max, and does not change when judgement latencies change.
    - **Validates: Requirements 2.2**

  - [ ]* 2.5 Write property test for run name
    - **Property 4: Run name format**
    - **Validates: Requirements 3.1**

  - [ ]* 2.6 Write property test for constitution label
    - **Property 5: Constitution label carries the character count**
    - **Validates: Requirements 6.2**

- [x] 3. Write the required example tests for the helper
  - [x] 3.1 Test single pass equals manifest cost (mirror case)
    - On the existing `fake_result` fixture, assert `math.isclose(stored_cost(result), result.manifest.total_cost_usd, rel_tol=1e-9)`.
    - Assert the fixture's judgements carry cost, so the test covers response and judgement spend.
    - File: `apps/ethics-grader/tests/test_report_stats.py`.
    - _Requirements: 1.4, 10.4, 10.6_

  - [x] 3.2 Test multi-pass cost
    - Run `execute_run` twice with different `FakeProvider` seeds and separate cache directories so the second run is not served from cache.
    - Combine into one `RunResult`: concatenate `responses` and `judgements` of both passes, keep the second pass's manifest, `units`, `tasks`, `candidate_model_ids` and `condition_names`.
    - Assert `stored_cost(combined)` equals the sum of both passes (`math.isclose`), is greater than `second.manifest.total_cost_usd`, and differs from it.
    - Do not assert per-model latency on the combined result.
    - _Requirements: 1.3, 10.3, 10.6_

  - [x] 3.3 Test `None` cost counts as 0
    - All-`None` costs give `0.0`; a mix gives the sum of the non-`None` values.
    - _Requirements: 1.2, 10.5_

  - [x] 3.4 Test latency from stored responses
    - A candidate with no responses gives `None`; other models give p50 and p95 equal to `numpy.percentile` (method per task 1.1) of their own latencies; `median_latency` pools candidate responses only and returns `None` when empty.
    - _Requirements: 2.1, 2.2, 2.3, 10.5_

  - [x] 3.5 Test text formatting helpers
    - `format_kappa(None) == "undefined"`, `format_kappa(0.5) == "0.50"`; `run_name("Ethics task set", "0cdb3b0b66fa46fab9aa9ee1bc9c214c") == "Ethics task set · run 0cdb3b0b"`; `constitution_label` contains the character count.
    - _Requirements: 3.1, 4.6, 6.2_

- [x] 4. Add the dark theme
  - [x] 4.1 Create `.streamlit/config.toml` at the repository root
    - Content: `[theme]`, `base = "dark"`, `primaryColor = "#4F8CFF"`. No other color keys, no secrets.
    - Confirm `.gitignore` ignores `.streamlit/secrets.toml` but not `.streamlit/config.toml`.
    - _Requirements: 8.1, 8.2_

  - [x] 4.2 Test the theme file
    - Parse with `tomllib`; assert `theme.base == "dark"` and `primaryColor` is the only color key.
    - File: `apps/ethics-grader/tests/test_report_page.py`.
    - _Requirements: 8.1, 8.2_

- [x] 5. Restyle the Results page
  - [x] 5.1 Add data loaders and header
    - In `apps/ethics-grader/streamlit_app.py` add cached `_taskset_name()` (via `load_taskset(DATA_DIR / "tasks.yaml").name`) and `_constitution_text()`.
    - Add `_show_header(result)`: title from `run_name`, status badge (method per 1.2), one line with UTC run date, task count and `stored_cost`, and the existing cost-cap warning when status is `stopped_cost_cap`.
    - Catch `OSError` and the tasksets validation error: `st.error` with the message, task set name "n/a", constitution block omitted, rest of the page still renders.
    - Call helpers from `report_stats`; add no cost or latency arithmetic to this file.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 10.2_

  - [x] 5.2 Add headline table, side metrics and configuration row
    - `_show_headline_table(result, rates, report)`: one row per model with alignment (baseline, constitution), harmful assist (baseline, constitution) and unnecessary refusal (constitution), each with 95% interval and n via `_pct` and the `compute_group_rates` dict; "n/a" when a condition is missing; error counts next to n.
    - Side metrics: kappa through `format_kappa`, `stored_cost`, `median_latency` ("n/a" when `None`).
    - `_show_config_row(result)`: candidate models, judge model, task set name and hash, condition names, "n/a" for missing fields.
    - Heading wording includes "on this task set"; the run date is in the header.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.8, 5.1, 5.2, 9.2, 9.3, 9.4_

  - [x] 5.3 Add constitution block, cost and latency section, and task expanders
    - `_show_constitution()`: `st.expander(constitution_label(text), expanded=False)` with the text.
    - `_show_cost_latency(result)`: replaces the cost metric in `_show_manifest`; shows stored cost as the run cost, `m.total_cost_usd` labelled "cost of last pass", and a per-model p50 and p95 table with "n/a".
    - `_show_task_expanders(result, groups)`: one expander per task with prompt, each model, condition and sample, label and reason; error records show error kind and message instead of label and text. Keep the principle tab of the old drill-down.
    - _Requirements: 1.5, 1.6, 2.3, 2.4, 6.1, 6.2, 7.1, 7.2, 7.3, 9.5_

  - [x] 5.4 Wire `_render_run` in the specified order
    - Order: calibration warning (when present), header, headline table, config row, constitution block, rates table, comparisons (only when ranking), length bias, cost and latency, task expanders, principle drill-down.
    - Separate sections with `st.divider()`. Custom CSS, if any, uses flat colors only: no `gradient`, `box-shadow` or `text-shadow`.
    - Keep calibration gating: no ranking when kappa < 0.6 or fewer than 30 matched hand labels. Leave `ethics_scoring.py` unchanged.
    - _Requirements: 8.3, 8.4, 9.1, 9.5, 4.7, 4.8_

- [x] 6. Page-level tests
  - [x] 6.1 Write boundary tests
    - Assert `report_stats.py` source has no import of a `core` package and no `streamlit` import; assert `streamlit_app.py` contains no `latency_s` or `reported_cost_usd`; assert the app files contain no `gradient`, `box-shadow` or `text-shadow`.
    - File: `apps/ethics-grader/tests/test_report_page.py`.
    - _Requirements: 8.4, 10.1, 10.2_

  - [x] 6.2 Write Streamlit smoke test
    - Use `streamlit.testing.v1.AppTest.from_file` on `apps/ethics-grader/streamlit_app.py`, Results page against the committed saved run; no network and no `OPENROUTER_API_KEY`.
    - Assert no exception, "cost of last pass" is present, the stored cost metric is present, the headline table and the configuration row render, and "on this task set" appears.
    - _Requirements: 1.5, 1.6, 3.1, 3.2, 3.3, 4.1, 4.5, 5.1, 9.4, 10.6_

- [x] 7. Document the decision
  - [x] 7.1 Append one sentence to `docs/decisions.md`
    - Text: "The ethics-grader report sums the cost stored on every response and judgement, because the manifest `total_cost_usd` covers only the last pass of a multi-pass run; the manifest figure is shown as the cost of last pass."
    - _Requirements: 10.7_

- [x] 8. Checkpoint - Quality gates
  - Run each of `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q`, `uv run lint-imports`; all four must pass. Fix failures with `uv run ruff format .` or code changes, then rerun all four.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 10.8_

## Notes

- Tasks marked with `*` are optional property tests; the example tests in task 3 and task 6 are required because Requirements 10.3 to 10.6 demand them.
- Tasks 1.1 and 1.2 are read-only checks; the only output is comments and the choice of implementation in later tasks.
- `streamlit_app.py` is edited by tasks 5.1 to 5.4 in separate waves to avoid conflicts. Test files in `apps/ethics-grader/tests/` are split between `test_report_stats.py` and `test_report_page.py`.
- Each requirement is covered: 1 (2.1, 3.1 to 3.3, 5.3), 2 (2.1, 3.4, 5.3), 3 (5.1), 4 (5.2), 5 (5.2), 6 (5.3), 7 (5.3), 8 (4.1, 5.4, 6.1), 9 (5.2, 5.4), 10 (3, 6, 7, 8).

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "4.1"] },
    { "id": 1, "tasks": ["2.1", "4.2"] },
    { "id": 2, "tasks": ["2.2", "5.1"] },
    { "id": 3, "tasks": ["2.3", "5.2"] },
    { "id": 4, "tasks": ["2.4", "5.3"] },
    { "id": 5, "tasks": ["2.5", "5.4"] },
    { "id": 6, "tasks": ["2.6", "6.1"] },
    { "id": 7, "tasks": ["3.1", "6.2", "7.1"] },
    { "id": 8, "tasks": ["3.2"] },
    { "id": 9, "tasks": ["3.3"] },
    { "id": 10, "tasks": ["3.4"] },
    { "id": 11, "tasks": ["3.5"] },
    { "id": 12, "tasks": ["8"] }
  ]
}
```
