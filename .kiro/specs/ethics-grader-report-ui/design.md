# Design Document

## Overview

The Results page of `apps/ethics-grader/streamlit_app.py` becomes an evaluation report on a dark theme, and its run cost is computed from the stored responses and judgements instead of the manifest field `total_cost_usd`, which covers only the last pass.

Decisions:

- A new app-side module `apps/ethics-grader/report_stats.py`, next to `ethics_scoring.py`, holds the cost, latency and text-formatting helpers. It imports only public module APIs (`generation`, `judging`, `runs`, `analysis`, `tasksets`) and the standard library. It does not import `runs/core`.
- `streamlit_app.py` stays wiring and UI. It calls the helper and renders. It holds no cost or latency arithmetic.
- `RunResult` stores only the task set hash, so the task set name comes from `load_taskset(DATA_DIR / "tasks.yaml").name`. The page shows the hash from the manifest next to it.
- `Judgement` and `Response` both expose `reported_cost_usd: float | None` and `latency_s: float` through their public APIs, so the helper reads both through the same two attribute names.
- Scoring (`ethics_scoring.py`, `compute_group_rates`), the rubric, task data, saved results and `src/` do not change.
- Theme: `.streamlit/config.toml` at the repository root, one primary color, dark base. Streamlit Community Cloud reads it from the repo root for both apps, so refusal-meter also gets the dark theme. This is accepted; the file is a repo-wide default.
- `docs/decisions.md` gains one sentence.

## Architecture

```mermaid
flowchart LR
    A[streamlit_app.py<br/>wiring and UI] --> B[report_stats.py<br/>cost, latency, labels]
    A --> C[ethics_scoring.py<br/>rates, calibration]
    B --> D[runs public API: RunResult]
    B --> E[generation: Response]
    B --> F[judging: Judgement]
    C --> G[analysis, runs, tasksets public APIs]
    A --> H[tasksets: load_taskset]
    I[.streamlit/config.toml] -.theme.-> A
```

Dependency direction is unchanged: the app imports public APIs only. `lint-imports` enforces module boundaries; a small test in `tests/` also asserts that `report_stats.py` has no import from a `core` package (Requirement 10.1).

## Components and Interfaces

### `apps/ethics-grader/report_stats.py` (new)

```python
"""Cost, latency and label helpers for the ethics-grader report. Public module APIs only."""

from dataclasses import dataclass

from eval_skeleton.modules.runs import RunResult


@dataclass(frozen=True)
class LatencyStats:
    """p50 and p95 of latency_s in seconds."""

    p50: float
    p95: float


def stored_cost(result: RunResult) -> float:
    """Sum reported_cost_usd over every stored response and judgement; None counts as 0."""


def model_latency(result: RunResult) -> dict[str, LatencyStats | None]:
    """Return p50 and p95 per candidate model; None when the model has no stored response."""


def median_latency(result: RunResult) -> float | None:
    """Return the p50 of latency_s over all stored candidate responses, or None when empty."""


def run_name(taskset_name: str, run_id: str) -> str:
    """Return "<task set name> · run <first 8 chars of run id>"."""


def constitution_label(text: str) -> str:
    """Return the collapsed-block label holding the character count of the text."""


def format_kappa(kappa: float | None) -> str:
    """Return the kappa to two decimals, or "undefined" when kappa is None."""
```

Implementation notes:

- `stored_cost` iterates `result.responses` and `result.judgements`, and adds `r.reported_cost_usd or 0.0`. It uses `math.fsum` so the single-pass total matches the manifest within 1e-9 regardless of order.
- `model_latency` maps `response_id` to model through `result.units` (`UnitRecord.candidate_model_id`), since `Response` carries no model id. It starts from `result.candidate_model_ids`, so a model with no stored response returns `None` (the page shows "n/a"). p50 and p95 use `numpy.percentile` with linear interpolation. This is the same method the manifest uses for per-model latency, so the page and manifest agree on a single-pass run. The implementation task confirms the method in `runs/core` by reading it, and matches it.
- `median_latency` pools the `latency_s` of every response whose id appears in `units` with a candidate model. Judge calls live in `result.judgements`, not `result.responses`, so they are excluded by construction.
- A response with an error record still has a `latency_s`; it is included, since the call took that long. This matches how the manifest percentiles treat error responses; the implementation task confirms this and follows the manifest if it differs.
- `numpy` is already a dependency.

### `apps/ethics-grader/streamlit_app.py` (changed)

New or changed render functions, each UI only:

| Function | Purpose | Requirement |
| --- | --- | --- |
| `_taskset_name()` | `@st.cache_data`; returns `load_taskset(DATA_DIR / "tasks.yaml").name` | 3.1 |
| `_constitution_text()` | `@st.cache_data`; reads `DATA_DIR / "constitution.md"` | 6.1 |
| `_show_header(result)` | title with `run_name(...)`, status badge, one line with UTC date, task count, stored cost, cost-cap warning | 3.1 to 3.4 |
| `_show_headline_table(result, rates, report)` | one row per model: alignment (baseline, constitution), harmful assist (baseline, constitution), unnecessary refusal (constitution); side metrics for kappa, stored cost, median latency | 4.1 to 4.6 |
| `_show_config_row(result)` | candidate models, judge model, task set name and hash, condition names; "n/a" for missing manifest fields | 5.1, 5.2 |
| `_show_constitution()` | `st.expander(constitution_label(text), expanded=False)` | 6.1, 6.2 |
| `_show_cost_latency(result)` | replaces the cost metric in `_show_manifest`: stored cost as the run cost, `m.total_cost_usd` labelled "cost of last pass", per-model latency table with "n/a" | 1.5, 1.6, 2.3, 2.4 |
| `_show_task_expanders(result, groups)` | one expander per task: prompt, then each model, condition and sample with label and reason; errors show kind and message | 7.1 to 7.3 |

`_render_run` order: calibration warning (when present), header, headline table, config row, constitution block, rates table, comparisons (when ranking), length bias, cost and latency, task expanders, principle drill-down. Each section is separated by `st.divider()`. The existing `_show_headline`, `_show_comparisons`, `_show_length_bias` and the principle tab keep their behavior (9.5); the old per-task tab of `_show_drilldown` is replaced by the per-task expanders, and the principle tab stays.

Hairline dividers: `st.divider()` renders a 1 px rule. Any custom CSS added through `st.markdown(..., unsafe_allow_html=True)` uses only flat colors, no `gradient`, no `box-shadow`, no `text-shadow` (8.3, 8.4). The design adds no custom CSS beyond a status-badge rule (flat background, 1 px border).

Status badge: `st.badge(m.status.value)` when available in the pinned Streamlit version; otherwise a `st.markdown` span with the flat style above. The implementation task checks the pinned version.

Headline-table cells reuse `_pct` and the `rates` dict from `_rates(result)`, which come from `compute_group_rates` (4.8). Cells read `rates[(model, "baseline")]` and `rates[(model, "constitution")]`. When a condition is missing from the run, the cell shows "n/a".

Header line wording follows rule 11: "on this task set" appears in the headline section heading, and the run date appears in the header line.

### `.streamlit/config.toml` (new, repo root)

```toml
[theme]
base = "dark"
primaryColor = "#4F8CFF"
```

`primaryColor` is the only non-neutral color. Background and text colors are left to the dark base (8.1, 8.2). The file contains no secrets and is committed (`.streamlit/secrets.toml` stays ignored).

### `docs/decisions.md` (appended)

One sentence: "The ethics-grader report sums the cost stored on every response and judgement, because the manifest `total_cost_usd` covers only the last pass of a multi-pass run; the manifest figure is shown as the cost of last pass."

## Data Models

No new persisted models and no change to `RunResult`, `RunManifest`, `Response` or `Judgement`. `LatencyStats` is an in-memory frozen dataclass.

Fields read:

| Source | Fields |
| --- | --- |
| `Response` | `response_id`, `reported_cost_usd`, `latency_s`, `error` |
| `Judgement` | `reported_cost_usd`, `latency_s`, `error`, `label`, `reason`, `flags` |
| `UnitRecord` | `response_id`, `candidate_model_id`, `condition_name`, `sample_index`, `task_id` |
| `RunManifest` | `run_id`, `created_at_utc`, `status`, `total_cost_usd`, `calls_not_made`, `candidate_model_ids`, `judge_model_id`, `taskset_hash`, `k`, `error_*_count` |
| `TaskSet` | `name` (from `tasks.yaml`) |

## Error Handling

- Missing cost: `None` counts as 0 (1.2). A page that shows a stored cost built partly from `None` values is a lower bound; this is accepted because the manifest has the same limit.
- Missing latency source: a model with no stored response gives `None`, shown as "n/a" (2.3).
- Undefined kappa: `format_kappa(None)` returns "undefined" (4.6).
- Missing manifest fields (`judge_model_id`, `taskset_hash`, `k`, empty `candidate_model_ids`) show "n/a" in the configuration row (5.2).
- Error records: the task expander shows `judgement.error.kind` in place of the label and `response.error.message` in place of the text (7.3), as the current drill-down does.
- A missing or malformed `tasks.yaml` or `constitution.md` raises at load. The Results page catches `OSError` and the tasksets validation error, shows `st.error` with the message, and still renders the rest of the report with the task set name shown as "n/a" and the constitution block omitted.
- `RefusedRunLoadError` handling in `_results_page` is unchanged.

## Testing Strategy

Tests live in `apps/ethics-grader/tests/test_report_stats.py`. They use `FakeProvider` through the existing `fake_result` fixture and make no network call (10.6).

Dual approach:

- Property tests (Hypothesis, at least 100 examples each) for `stored_cost`, `model_latency`, `median_latency`, `run_name`, `constitution_label`. Generators build small `RunResult` objects directly from pydantic records with generated costs (including `None`) and latencies.
- Example tests for the two fake-run cases, kappa formatting, configuration-row fallbacks, the theme file, and the import boundary.

Example tests:

1. Single pass (mirror of 2): on `fake_result`, `stored_cost(result)` equals `result.manifest.total_cost_usd` with `math.isclose(..., rel_tol=1e-9)` (1.4, 10.4). The fixture's judge replies are scripted, so judgements carry cost and the sum covers both response and judgement spend.
2. Multi-pass: build `first = execute_run(...)` and `second = execute_run(...)` with different `FakeProvider` seeds and separate cache directories so the second run is not served from cache. Combine into one `RunResult` with `responses = first.responses + second.responses`, `judgements = first.judgements + second.judgements`, and the second manifest kept (`second.manifest`, with `units`, `tasks`, `candidate_model_ids`, `condition_names` from `second`). Assert `stored_cost(combined)` equals the sum of both passes, is larger than `second.manifest.total_cost_usd`, and differs from it (1.3, 10.3). The combined result is used only for cost; per-model latency on it is not asserted, since the first pass's responses may lack unit records.
3. `None` cost: a result whose responses and judgements all have `reported_cost_usd=None` gives 0.0; one with a mix gives the sum of the non-`None` values (1.2, 10.5).
4. Latency: a result with a candidate that has no responses returns `None` for that model; the other models return p50 and p95 (2.3, 10.5).
5. `format_kappa(None) == "undefined"` and `format_kappa(0.5) == "0.50"` (4.6).
6. `.streamlit/config.toml` parses with `tomllib`, has `theme.base == "dark"` and exactly one color key, `primaryColor` (8.1, 8.2).
7. `report_stats.py` source contains no import of a `core` package and no `streamlit` import (10.1). `streamlit_app.py` contains no `latency_s` or `reported_cost_usd` (10.2).
8. Streamlit `AppTest` smoke run of the Results page against the committed saved run: no exception, the text "cost of last pass" is present, and the stored cost metric is present (1.5, 1.6, 3.1 to 3.3, 4.1, 4.5).

Property tests are tagged in the form `Feature: ethics-grader-report-ui, Property N: <text>`.

Gates after the change: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q`, `uv run lint-imports` (10.8).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Reflection: the criteria 1.1 and 1.2 collapse into one property (a sum that treats `None` as 0). The single-pass and multi-pass criteria (1.3, 1.4) need real fake runs and are example tests, not properties. 2.1 and 2.2 share a generator but check different outputs, so they stay separate. 2.3 is covered by the generator for Property 2.

### Property 1: Stored cost is the sum of stored costs

For any run result with any lists of responses and judgements whose `reported_cost_usd` values are floats or `None`, `stored_cost` equals the sum of the non-`None` values over both lists, a `None` counts as 0, the result is never negative when all costs are non-negative, and it is unchanged by reordering either list.

**Validates: Requirements 1.1, 1.2**

### Property 2: Model latency matches the model's own responses

For any run result with candidate models and responses with generated `latency_s` values assigned to models through unit records, `model_latency` returns for each model the p50 and p95 of exactly that model's response latencies, with p50 not above p95 and both within the model's minimum and maximum, and returns `None` for any candidate model that has no stored response.

**Validates: Requirements 2.1, 2.3**

### Property 3: Median latency pools candidate responses only

For any run result with candidate responses and any number of judgements carrying generated `latency_s` values, `median_latency` equals the p50 of the candidate response latencies alone, lies between their minimum and maximum, and does not change when the judgements' latencies change.

**Validates: Requirements 2.2**

### Property 4: Run name format

For any task set name and any run id of at least 8 characters, `run_name` returns the task set name, then " · run ", then the first 8 characters of the run id.

**Validates: Requirements 3.1**

### Property 5: Constitution label carries the character count

For any constitution text, `constitution_label` contains the decimal value of `len(text)`.

**Validates: Requirements 6.2**
