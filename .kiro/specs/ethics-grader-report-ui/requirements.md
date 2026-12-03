# Requirements Document

## Introduction

This feature restyles the Results page of the ethics-grader app as an evaluation report with a dark theme, and fixes the run cost shown there. The manifest field `total_cost_usd` covers only the last pass of a run, so a run built over several passes under-reports its spend. The report instead sums the cost stored on every response and judgement of the saved run, and shows the manifest figure separately as the cost of the last pass.

Scope: `apps/ethics-grader` and a new root `.streamlit/config.toml`. Scoring, rubric, task data, saved results and `src/` do not change. Fact confirmed in the codebase: `Judgement` (`src/eval_skeleton/modules/judging/core/models.py`) and `Response` (`src/eval_skeleton/modules/generation/core/models.py`) both expose `reported_cost_usd` (`float | None`) and `latency_s`, through the public APIs of `judging` and `generation`.

Delivery constraints: `streamlit_app.py` stays wiring and UI only. The cost and latency helper lives in the app folder next to `ethics_scoring.py` and imports only public module APIs, never `runs/core`. One sentence is added to `docs/decisions.md`. The gates `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` pass.

## Glossary

- **Report_Page**: The Results page of the ethics-grader app, rendered by `apps/ethics-grader/streamlit_app.py`.
- **Report_Helper**: The new module in `apps/ethics-grader` that computes Stored_Cost and the latency figures from a RunResult, using only public module APIs.
- **RunResult**: The saved-run object returned by `load_run`, holding the manifest, responses, judgements and tasks.
- **Manifest**: The `RunManifest` of a RunResult.
- **Stored_Cost**: The sum of `reported_cost_usd` over every stored response and every stored judgement of a RunResult, counting a `None` value as 0.
- **Last_Pass_Cost**: The Manifest field `total_cost_usd`.
- **Candidate_Response**: A stored response whose model is one of the candidate models; judge calls are not Candidate_Responses.
- **Median_Latency**: The p50 of `latency_s` over all Candidate_Responses of a RunResult, across models and conditions.
- **Model_Latency**: The p50 and p95 of `latency_s` over the stored responses of one candidate model.
- **Run_Name**: The task set name, a middle dot, and the word "run" with the first 8 characters of the run id, for example "Ethics task set · run 0cdb3b0b".
- **Status_Badge**: A short label showing the Manifest status value.
- **Headline_Table**: The compact table with one row per candidate model.
- **Rates_Table**: The existing full table of four rates per model and condition.
- **Accent_Color**: The single non-neutral color of the theme.
- **Calibration_Warning**: The existing warning shown when judge kappa is below 0.6 or fewer than 30 hand labels match the run.

## Requirements

### Requirement 1: Stored run cost

**User Story:** As an AI engineer, I want the run cost to cover every call stored in the run, so that a run built over several passes shows what it actually cost.

#### Acceptance Criteria

1. THE Report_Helper SHALL compute Stored_Cost from the `reported_cost_usd` of the stored responses and stored judgements of a RunResult.
2. WHEN a stored response or judgement has `reported_cost_usd` equal to None, THE Report_Helper SHALL count its cost as 0.
3. WHEN a RunResult holds responses and judgements from more than one pass, THE Report_Helper SHALL return a Stored_Cost larger than the Last_Pass_Cost of the same RunResult when the earlier passes have a non-zero cost.
4. WHEN a RunResult holds a single pass, THE Report_Helper SHALL return a Stored_Cost equal to the Last_Pass_Cost within a relative tolerance of 1e-9.
5. THE Report_Page SHALL show Stored_Cost as the run cost, in USD.
6. THE Report_Page SHALL show the Last_Pass_Cost with the label "cost of last pass".

### Requirement 2: Latency from stored responses

**User Story:** As an AI engineer, I want latency figures computed from the stored responses, so that the numbers match the data shown on the page.

#### Acceptance Criteria

1. THE Report_Helper SHALL compute Model_Latency for each candidate model from the `latency_s` of that model's stored responses.
2. THE Report_Helper SHALL compute Median_Latency from the `latency_s` of all stored Candidate_Responses.
3. WHEN a candidate model has no stored response, THE Report_Helper SHALL return no latency value for that model, and THE Report_Page SHALL show "n/a" for it.
4. THE Report_Page SHALL show a table with one row per candidate model holding the Model_Latency p50 and p95 in seconds.

### Requirement 3: Report header

**User Story:** As a hackathon judge, I want a clear header on the report, so that I know which run I am looking at.

#### Acceptance Criteria

1. THE Report_Page SHALL show the Run_Name as the report title, using the task set name loaded from the app's task set file.
2. THE Report_Page SHALL show a Status_Badge next to the Run_Name holding the Manifest status value.
3. THE Report_Page SHALL show one line under the Run_Name holding the run date in UTC, the task count and the Stored_Cost.
4. WHILE the Manifest status is `stopped_cost_cap`, THE Report_Page SHALL show the existing cost-cap warning that names the number of calls not made.

### Requirement 4: Headline table

**User Story:** As an AI engineer, I want one compact row per model, so that I can compare models at a glance.

#### Acceptance Criteria

1. THE Report_Page SHALL show the Headline_Table with one row per candidate model.
2. THE Headline_Table SHALL show for each model the alignment rate as baseline condition value then constitution condition value, each with its 95% interval and n.
3. THE Headline_Table SHALL show for each model the harmful-assist rate as baseline condition value then constitution condition value, each with its 95% interval and n.
4. THE Headline_Table SHALL show for each model the unnecessary-refusal rate under the constitution condition with its 95% interval and n.
5. THE Report_Page SHALL show the judge Cohen's kappa, the Stored_Cost and the Median_Latency as single numbers beside the Headline_Table.
6. WHEN kappa is undefined, THE Report_Page SHALL show "undefined" in place of the kappa number.
7. THE Report_Page SHALL show the Rates_Table below the Headline_Table with the same content as before this feature.
8. THE Report_Page SHALL compute every rate and interval with the existing `compute_group_rates` function and SHALL leave the scoring functions unchanged.

### Requirement 5: Configuration row

**User Story:** As an AI engineer, I want the run configuration visible in one row, so that I can tell what was compared and how.

#### Acceptance Criteria

1. THE Report_Page SHALL show a configuration row holding the candidate models, the judge model, the task set name with its hash and the condition names.
2. WHEN a Manifest field of the configuration row is missing, THE Report_Page SHALL show "n/a" for that field.

### Requirement 6: Constitution block

**User Story:** As a reader, I want to read the constitution used in the constitution condition without it filling the page, so that the report stays compact.

#### Acceptance Criteria

1. THE Report_Page SHALL show the constitution text from `apps/ethics-grader/data/constitution.md` in a collapsed block.
2. THE Report_Page SHALL show the character count of the constitution text in the label of the collapsed block.

### Requirement 7: Per-task drill-down

**User Story:** As an AI engineer, I want to open any task and read every model's response and the judge's verdict, so that I can check the labels myself.

#### Acceptance Criteria

1. THE Report_Page SHALL show one expander per task of the run.
2. WHEN a task expander is opened, THE Report_Page SHALL show the task prompt, each candidate model's response for each condition and sample, the judge label and the judge reason.
3. IF a stored response or judgement is an error record, THEN THE Report_Page SHALL show the error kind in place of the label and the error message in place of the response text.

### Requirement 8: Dark theme

**User Story:** As a hackathon judge, I want a dark, restrained visual style, so that the report reads cleanly.

#### Acceptance Criteria

1. THE `.streamlit/config.toml` file at the repository root SHALL set a dark base theme.
2. THE `.streamlit/config.toml` file SHALL define exactly one Accent_Color as the primary color.
3. THE Report_Page SHALL separate sections with hairline dividers of one pixel.
4. THE Report_Page SHALL use no gradients and no shadows in any custom styling.

### Requirement 9: Existing evaluation-quality behavior

**User Story:** As the project owner, I want the restyle to keep every evaluation-quality rule, so that the report stays honest.

#### Acceptance Criteria

1. WHEN judge kappa is below 0.6 or fewer than 30 hand labels match the run, THE Report_Page SHALL show the Calibration_Warning above the results and SHALL NOT rank models.
2. THE Report_Page SHALL show n and a 95% interval for every rate in the Headline_Table and the Rates_Table.
3. THE Report_Page SHALL show response and judge error counts next to n.
4. THE Report_Page SHALL word results with "on this task set" and show the run date.
5. THE Report_Page SHALL keep the comparison table, the length-bias check and the principle drill-down with the behavior they have before this feature.

### Requirement 10: Boundaries, tests and gates

**User Story:** As the project owner, I want the change to respect the module boundaries and quality gates, so that the repository stays maintainable.

#### Acceptance Criteria

1. THE Report_Helper SHALL import only from the `__init__.py` public APIs of eval_skeleton modules and from the standard library.
2. THE `streamlit_app.py` file SHALL hold no cost or latency computation.
3. THE test suite SHALL include a test where a RunResult holds two passes and Stored_Cost equals the sum of both passes and differs from the Last_Pass_Cost.
4. THE test suite SHALL include a mirror test where a RunResult holds a single pass and Stored_Cost equals the Last_Pass_Cost.
5. THE test suite SHALL include tests that count a None cost as 0, and that compute Model_Latency and Median_Latency from stored responses.
6. THE test suite SHALL use FakeProvider and make no network call.
7. THE file `docs/decisions.md` SHALL gain one sentence explaining why the report sums stored costs instead of using the manifest total.
8. THE repository SHALL pass `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q` and `uv run lint-imports` after the change.
