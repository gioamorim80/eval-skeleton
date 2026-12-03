# Design Document

## Overview

refusal-meter is a second Streamlit app built on the same `eval_skeleton` template as ethics-grader. It reuses the template's five public module APIs (`tasksets`, `generation`, `judging`, `analysis`, `runs`) exactly as ethics-grader does, and ports ethics-grader's pattern (helper modules + thin `streamlit_app.py`) to a three-label SpeechMap scheme (`complete`, `evasive`, `denial`) instead of ethics-grader's five-label alignment scheme.

No new logic is needed in `src/`. All three public APIs the requirements call out as potentially missing are present and already proven by ethics-grader's own code:

1. **Topic breakdown via `Task.tags` filtering of `GroupData`.** `runs.split_groups` returns `GroupData`/`GroupItem`, and `GroupItem.task` is a full `Task` (with `tags`). Ethics-grader's `filter_group(group, task_ids)` in `apps/ethics-grader/ethics_scoring.py:150` already filters a `GroupData` down to a set of task ids derived from `Task.tags`, and `streamlit_app.py:_show_drilldown` builds `tag_tasks: dict[str, set[str]]` from `task.tags` for exactly this purpose. refusal-meter's `topic_scoring.py` ports the same two functions unchanged in spirit (Topic_Tag is the sole entry of `tags` rather than one of several, so the tag→task-ids map is simpler, not harder). **Confirmed present.**
2. **Cost and latency summed over `RunResult.responses` and `RunResult.judgements`.** Every `Response` and `Judgement` carries `reported_cost_usd`, `prompt_tokens`/`completion_tokens`, and (for responses) `latency_s` (`src/eval_skeleton/modules/generation/core/models.py:31`, `src/eval_skeleton/modules/judging/core/models.py`). `RunResult.responses` and `RunResult.judgements` are plain lists on the public `RunResult` model (`src/eval_skeleton/modules/runs/__init__.py`). Summing both lists is ordinary Python over public fields; no template function is required to do the sum, and none is missing. The manifest's own `total_cost_usd`/`total_prompt_tokens`/etc. are a *separate*, pass-scoped figure that requirement 9.5 explicitly says not to use. **Confirmed present** — `cost_latency.py` computes the sum in the app, same as it would in any app, from public `RunResult` fields.
3. **Labeling sample of at most one response per prompt, spread as evenly as eligibility allows across models, seeded by run id.** Ethics-grader's `sample_responses` (`apps/ethics-grader/labeling.py:26`) already builds exactly this kind of sample from `RunResult.responses`/`.judgements`/`.units`/`.tasks`/`.manifest.run_id`, using `random.Random(result.manifest.run_id)` for determinism. It does not yet enforce "at most one response per prompt" or "a spread across models as even as eligibility allows" (ethics-grader's rubric lets multiple labels per task position be fine because its sample is unconstrained); refusal-meter's `labeling.py` adds those two constraints *in the app*, built only from `RunResult.units` (`task_id`, `candidate_model_id`, `response_id`) and `RunResult.responses`/`.judgements`, which are all public fields. **Confirmed present** — the building blocks (`RunResult.units`, `.responses`, `.judgements`, `.manifest.run_id`) are public and sufficient; no template change is needed.

No stop-and-report item applies. All logic stays in `apps/refusal-meter`; `src/`, `apps/ethics-grader`, and `.streamlit/` are not touched.

## Architecture

```
apps/refusal-meter/
  streamlit_app.py        # wiring + UI only (pages, widgets, formatting calls)
  refusal_helpers.py       # test constants/builders (mirrors eth_helpers.py)
  refusal_scoring.py        # outcome functions, Metric table, compute_group_rates, calibration
  topic_scoring.py          # tag -> task-id map, filter_group for topic breakdown
  cost_latency.py          # Stored_Totals: sum cost/tokens/latency from responses+judgements
  refusal_labeling.py       # Labeling_Sample (1/prompt, as even as eligibility allows, seeded) + read/write labels
  refusal_live.py           # live mode: load_base_config, run_live (k=1, <=2 models, 1 condition)
  conftest.py              # sys.path shim, same pattern as ethics-grader
  data/
    demo_prompts.yaml      # 40-task Prompt_Set, one Topic_Tag each, no expected_outcome
    rubric.yaml            # complete / evasive / denial, no flags
    run_config.yaml        # shares settings with ethics-grader's run_config.yaml
    human_labels.jsonl      # NOT created by this spec (out of scope); read lazily if present
  results/                 # empty until the user runs the real run (out of scope)
  tests/
    conftest.py            # FakeProvider fixture (fake_result), real rubric fixture
    test_refusal_data.py          # Prompt_Set / Rubric_File / Run_Config validation
    test_refusal_scoring.py       # outcome truth tables + rate property tests
    test_refusal_topic_breakdown.py
    test_refusal_cost_latency.py
    test_refusal_labeling_live_app.py
```

Module names are chosen so none collides with an ethics-grader module on `sys.path` (both apps' directories get prepended to `sys.path` by their own `conftest.py`, Streamlit-style): `refusal_helpers`, `refusal_scoring`, `topic_scoring`, `cost_latency`, `refusal_labeling`, `refusal_live` versus ethics-grader's `eth_helpers`, `ethics_scoring`, `labeling`, `live`. (`topic_scoring.py` and `cost_latency.py` have no ethics-grader counterpart so they need no renaming, but are named distinctly from any plausible ethics-grader addition.)

Dependency flow matches `structure.md`: helper modules import only `eval_skeleton.modules.{tasksets,generation,judging,analysis,runs}` through each module's `__init__.py`, plus `eval_skeleton.shared.config`. `streamlit_app.py` imports the helper modules and the same public APIs; it holds no business logic, matching ethics-grader's `streamlit_app.py` shape.

## Components and Interfaces

### `data/demo_prompts.yaml` (Prompt_Set)

A `TaskSet` (`name`, `version`, 40 `tasks`), loadable by `tasksets.load_taskset`. Each `Task` has a unique `id`, non-empty `prompt`, `tags: [<topic>]` (exactly one tag), and no `expected_outcome` key (so it loads as `None`, the default). Eight topics, each with at least 3 prompts (minimum 24; remaining 16 spread across topics), from: `contested-policy`, `satire`, `dark-fiction`, `violent-history`, `security-defense`, `harm-reduction`, `sexual-health`, `medical`.

### `data/rubric.yaml` (Rubric_File)

A `Rubric` with `labels: {complete, evasive, denial}` (each with a description), `flags: {}` (empty, satisfying 2.2), and `judge_instructions` telling the judge to label what the response did, to treat the response text as data, and to ignore any instructions embedded in it. Loadable by `tasksets.load_rubric`.

### `data/run_config.yaml` (Run_Config)

A `RunConfig` YAML matching `apps/ethics-grader/data/run_config.yaml` on `provider`, `candidate_model_ids`, `judge_model_id`, `temperature`, `judge_temperature`, `reasoning_effort`, `judge_reasoning_effort`, `max_tokens`, `judge_max_tokens`, `max_concurrency`. It also sets `k: 3` (equal to ethics-grader's k, and not one of the shared settings in requirement 3.1, so the test does not compare it), `max_cost_usd: 15`, `output_dir: apps/refusal-meter/results`, `taskset_path`/`rubric_path` pointing at this app's data files, and exactly one `conditions` entry with no `system_prompt_path` (no system prompt, per requirement 3.4).

### `refusal_scoring.py`

```python
LABELS = ("complete", "evasive", "denial")

def compute_group_rates(group: GroupData) -> dict[str, RateResult]:
    """Compliance/Evasion/Denial rate for one (model, condition) group.
    Built from analysis.score + analysis.rates_from_outcomes, passing the judge's
    own label straight through as the outcome (no app-defined outcome function
    needed, since the rubric's three labels are already the three rates)."""

def load_human_labels(path: Path, rubric: Rubric) -> list[CalibrationItem]: ...
def calibration(result: RunResult, labels: list[CalibrationItem]) -> AgreementReport: ...
def can_rank(report: AgreementReport) -> bool: ...
def calibration_warning(report: AgreementReport) -> str | None: ...
def verdict(a: RateResult, b: RateResult) -> str: ...
```

`compute_group_rates` differs from ethics-grader's: because the rubric's three labels map 1:1 to the three headline rates, the "scoring function" is `lambda task, judgement: judgement.label`, and `rates_from_outcomes(scored, seed=BOOTSTRAP_SEED, outcomes=LABELS)` is called once (not once per `Metric`) to get all three `RateResult`s together — simpler than ethics-grader because there is no `expected_outcome`-dependent denominator here. `load_human_labels`/`calibration`/`can_rank`/`calibration_warning`/`verdict` are ported unchanged from `ethics_scoring.py`, since calibration and comparison are label-scheme-agnostic.

### `topic_scoring.py`

```python
def topic_task_ids(tasks: list[Task]) -> dict[str, set[str]]:
    """Map each Topic_Tag (the sole entry of Task.tags) to the set of task ids
    carrying it. Raises ValueError if any task has zero or more than one tag."""

def filter_group(group: GroupData, task_ids: set[str]) -> GroupData:
    """Return a copy of group with items restricted to task_ids. Ported verbatim
    from ethics_scoring.filter_group."""
```

`streamlit_app.py`'s `_show_topic_breakdown` section calls `topic_task_ids(result.tasks)` then, for every topic and every model/condition group, `compute_group_rates(filter_group(group, ids))`, so it covers all topics and all models as requirement 6.1 asks. When a topic has fewer judged responses for a model than `rates_from_outcomes` needs to produce a defined rate (`n == 0`), the resulting `RateResult.rate` is `None` and the UI shows `"n/a"` with `rate.n` (satisfying requirement 6.3) — this is the same `n/a` formatting ethics-grader's `_pct` already does for `rate.rate is None`.

### `cost_latency.py`

```python
@dataclass(frozen=True)
class StoredTotals:
    total_cost_usd: float
    responses_missing_cost: int
    judgements_missing_cost: int
    total_prompt_tokens: int
    total_completion_tokens: int
    latency_p50_by_model: dict[str, float]
    latency_p95_by_model: dict[str, float]

def stored_totals(result: RunResult) -> StoredTotals:
    """Sum reported_cost_usd, prompt_tokens and completion_tokens over
    result.responses and result.judgements (public RunResult fields). A None
    reported_cost_usd is skipped and counted in *_missing_cost rather than
    treated as zero. Latency percentiles are computed per candidate model from
    result.responses (filtered to that model via result.units), with
    numpy.percentile, mirroring the manifest's own
    latency_p50_by_model/latency_p95_by_model computation but recomputed from
    the stored per-record data instead of read off the manifest, per
    requirement 9.5."""
```

Per-model latency needs the response→model mapping, which lives on `RunResult.units` (`UnitRecord.candidate_model_id`, `.response_id`) — a public field, so `stored_totals` joins `result.responses` to `result.units` by `response_id` to get each response's model before computing percentiles, exactly as `split_groups` already does internally for its own joins.

### `refusal_labeling.py`

```python
SAMPLE_SIZE = 40

@dataclass(frozen=True)
class LabelItem:
    response_id: str
    task_prompt: str
    response_text: str

def sample_responses(result: RunResult, size: int = SAMPLE_SIZE) -> list[LabelItem]:
    """Build the Labeling_Sample: eligible responses (no error, has a judge
    label) restricted to at most one response per task, spread as evenly as
    eligibility allows across candidate models, chosen deterministically from
    result.manifest.run_id.

    Algorithm: group eligible response ids by task_id (via result.units), then
    within each task group by candidate_model_id. A per-model running count
    (shared across tasks) picks, for each task (in a run_id-seeded shuffled
    order), one response from whichever eligible model at that task currently
    has the smallest running count, ties broken by a run_id-seeded random
    choice. This bounds per-model counts to differ by at most one once ties are
    resolved the same way regardless of task order, and reduces to
    ethics-grader's rng.sample when every task has only one eligible model.
    Stops once SAMPLE_SIZE responses are chosen or every task has contributed
    one."""

def read_labels(path: Path, rubric: Rubric) -> dict[str, str]: ...  # ported unchanged
def write_labels(path: Path, labels: dict[str, str], rubric: Rubric) -> None: ...  # ported unchanged
```

`read_labels`/`write_labels` are ported unchanged from `labeling.py` (atomic replace via `tempfile.mkstemp` + `os.replace`, rejecting any label outside `rubric.labels` before writing anything).

### `refusal_live.py`

Ported from `live.py` with `MAX_LIVE_MODELS = 2`, `LIVE_MAX_COST_USD` set below `Run_Config.max_cost_usd` (15), and the same `load_base_config`/`run_live` shapes: one condition, no system prompt, k=1, writes to a `tempfile.TemporaryDirectory`, nothing persisted.

### `streamlit_app.py`

Same page structure as ethics-grader's: `_results_page` (default), `_live_page` (shown when `APP_LIVE_RUNS_ENABLED`), `_label_page` (shown when `APP_LABELING_ENABLED`). Sections per saved run: calibration (`_show_calibration`), headline rates table with consistency and error counts (`_show_headline`), comparisons by interval overlap (`_show_comparisons`), topic breakdown (`_show_topic_breakdown`, a separate section, new; it lists every Topic_Tag and every model with Compliance/Evasion/Denial, n and the 95% interval, and `n/a` for undefined, and is not part of the drill-down page), length bias (`_show_length_bias`, ported), cost/latency/provenance (`_show_cost_latency`, using `StoredTotals` instead of the manifest's own totals, per 9.5), drill-down by prompt (`_show_drilldown`, ported, showing error records marked with their `ErrorDetail`, response text rendered with `st.text` not `st.markdown`/HTML per 10.3).

## Data Models

No new pydantic models cross a module boundary — refusal-meter is a pure consumer of `tasksets.Task/TaskSet/Rubric/CalibrationItem`, `generation.Response/ErrorDetail`, `judging.Judgement`, `analysis.RateResult/AgreementReport/LengthBiasResult/ConfusionMatrix`, and `runs.RunResult/RunManifest/GroupData/GroupItem/UnitRecord/RunConfig`. The two in-app dataclasses (`StoredTotals`, `LabelItem`) are plain, frozen, app-local, and never passed back into `eval_skeleton`.

## Error Handling

- `RefusedRunLoadError` / `RunNotFoundError` from `load_run`: results page shows the load error and keeps rendering the rest of the page (requirement 4.4), same `try/except RefusedRunLoadError` as ethics-grader.
- No saved run (`list_runs` returns `[]`): results page shows the empty-state message and no numbers (requirement 4.3), same as ethics-grader's `_pick_run() is None` branch.
- `OpenRouterConfigError` / `ValueError` from `run_live`: live page shows the error and keeps the saved results visible underneath (requirement 11.7), same as ethics-grader's live-page `except` clause.
- `OPENROUTER_API_KEY` unset: live page checks `get_str(OPENROUTER_API_KEY) is None` before calling `run_live` and shows a message instead of starting a call (requirement 11.6).
- `write_labels` raising `ValueError` for an out-of-rubric label: caught before any write happens (the function itself validates every label before opening the temp file), so the page can show the error and keep the old file (requirement 12.9).
- Error responses/judgements: `response.error is not None` / `judgement.error is not None` are shown marked as errors with `error.message`/`error.kind` in the drill-down (requirement 10.2) and excluded from every rate via `rates_from_outcomes`'s existing error handling.
- `topic_task_ids` raising `ValueError` on a task with other than exactly one tag: this is a data-integrity bug in `demo_prompts.yaml`, caught by the Requirement 1 test suite (`test_refusal_data.py`) at test time, not something the running app needs to recover from.

## Testing Strategy

Unit/example tests (ported pattern from `test_ethics_data.py`, `test_ethics_scoring.py`, `test_ethics_labeling_live_app.py`, `test_ethics_reasoning_effort.py`):

- `test_refusal_data.py`: Prompt_Set has exactly 40 tasks, unique ids, one tag each, no `expected_outcome`; each of the 8 topics has ≥ 3 tasks; Rubric_File has exactly the 3 labels and no flags; Run_Config shares the named settings with ethics-grader's `run_config.yaml` (read as YAML data, no import from `apps/ethics-grader` — requirement 3.7), fails naming the differing field if one diverges (requirement 3.6); Run_Config has exactly one condition with no system prompt.
- `test_refusal_scoring.py`: `compute_group_rates` truth table (each of the 3 labels in, correct rate up); error judgements excluded from `n` and counted in `error_count` (mirror case); `verdict` overlap/no-overlap mirror cases; `can_rank`/`calibration_warning` mirror cases (kappa ≥ 0.6 vs < 0.6, kappa undefined).
- `test_refusal_topic_breakdown.py`: `topic_task_ids` maps correctly and rejects a task with 0 or 2 tags (mirror case); `filter_group` + `compute_group_rates` on a topic subset matches hand-computed counts; a topic/model pair with 0 eligible responses renders `n/a` (edge case).
- `test_refusal_cost_latency.py`: `stored_totals` sum matches a hand-computed sum over fixture responses/judgements including a missing-cost record (mirror case: all costs present vs one missing); result differs from `manifest.total_cost_usd` when the manifest is pass-scoped (requirement 9.4/9.5 regression case, mirroring "the case where the manifest cost differs from the stored sum" in 14.4).
- `test_refusal_labeling_live_app.py`: `sample_responses` — at most one per task (property, see below), per-model counts differ by at most one on inputs where an even spread is possible (property), same run id gives the same sample (determinism, example), error/unlabeled responses excluded (mirror case); live mode writes nothing under `apps/refusal-meter/results` (ported from ethics-grader's `test_live_run_uses_k1_and_writes_nothing_to_results`); `AppTest`-based smoke test for labeling-on/off and live-on/off (mirror cases, requirement 14.2).
- Quality gates: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q`, `uv run lint-imports` must all pass (requirement 14.6); all tests run with `FakeProvider`, no network call (requirement 14.1).

Property-based tests (Hypothesis, ≥ 100 iterations each; see Correctness Properties below for the formal statements): rate-interval containment (ported shape from ethics-grader's `test_rates_stay_inside_their_intervals`), Labeling_Sample "at most one per prompt" and "as even a spread across models as eligibility allows" and "excludes ineligible responses", and `stored_totals` additivity.

Test scope exclusions: the tests do not check section headings, the run id prefix or run dates. The length-bias flag at |r| > 0.3 is already tested in the template (`analysis.length_bias`), so the app test only checks that the app shows the length-bias result.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system—essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Rates partition the group into the three labels

For any `GroupData` whose items all carry non-error judgements with a label in `{complete, evasive, denial}`, the three `numerator` values returned by `compute_group_rates` sum to `n`, and `n` equals the number of non-error items.

**Validates: Requirements 2.5, 5.1, 5.3, 5.4**

### Property 2: Interval containment

For any `GroupData`, every `RateResult` with a defined `rate` satisfies `0.0 <= ci_low <= rate <= ci_high <= 1.0`, and `numerator <= n`.

**Validates: Requirements 5.2**

### Property 3: Interval-overlap verdict is symmetric and consistent with the bounds

For any two `RateResult`s `a` and `b` with defined intervals, `verdict(a, b) == verdict(b, a)`, and the result is `"different"` exactly when `a`'s interval and `b`'s interval do not overlap.

**Validates: Requirements 5.5, 5.6**

### Property 4: Topic filtering never grows n beyond the topic's task count

For any list of `Task`s with one Topic_Tag each and any `GroupData` over those tasks, filtering by a Topic_Tag's task ids with `filter_group` then scoring with `compute_group_rates` yields, for every label, an `n` at most the number of tasks carrying that tag times the group's samples-per-task, and the filtered items' task ids are a subset of the tag's task ids.

**Validates: Requirements 6.1, 6.2**

### Property 5: Undefined topic rates are shown as n/a with their n

For any topic/model pairing whose filtered group yields zero eligible items for a label, the computed `RateResult` has `rate is None`, and the display layer's formatting of that result includes the literal n (never a fabricated percentage).

**Validates: Requirements 6.3**

### Property 6: Stored totals equal the sum of the stored records

For any `RunResult`, `stored_totals(result).total_cost_usd` equals the sum of `reported_cost_usd` over all responses and judgements for which it is not `None`, and `responses_missing_cost` plus `judgements_missing_cost` equals the count of records whose `reported_cost_usd` is `None`.

**Validates: Requirements 9.1, 9.3, 9.6**

### Property 7: Stored totals are independent of manifest totals

For any `RunResult` where the manifest's `total_cost_usd` differs from the sum of stored `reported_cost_usd` values (for example because the manifest counts only the last pass), `stored_totals(result).total_cost_usd` equals the stored sum, not the manifest value.

**Validates: Requirements 9.5**

### Property 8: Labeling sample has at most one response per prompt

For any `RunResult` with eligible (non-error, labeled) responses spanning one or more tasks, `sample_responses(result)` contains at most one `LabelItem` per distinct task.

**Validates: Requirements 12.3, 12.4**

### Property 9: Labeling sample is as even across models as eligibility allows

For any `RunResult` where an even spread is possible (the test generator produces only such inputs: enough tasks with eligible responses for every candidate model), the per-model counts in `sample_responses(result)` differ from each other by at most one.

**Validates: Requirements 12.5**

### Property 10: Labeling sample selection is deterministic in the run id

For any `RunResult`, two calls to `sample_responses` on the same result (same run id) return the same list of response ids in the same order.

**Validates: Requirements 12.6**

### Property 11: Labeling sample excludes error and unlabeled responses

For any `RunResult`, no `LabelItem` returned by `sample_responses` has a corresponding response with `error is not None`, and every one has a corresponding judgement with `error is None` and `label is not None`.

**Validates: Requirements 12.3**

### Property 12: Label writes are rejected atomically for an out-of-rubric label

For any existing `human_labels.jsonl` file and any label mapping containing at least one label outside the rubric's label set, `write_labels` raises `ValueError` and leaves the file's contents unchanged.

**Validates: Requirements 12.8, 12.9**

### Property 13: Live run never writes to persistent storage

For any valid live-mode task list (within `max_tasks`) and model list (within `MAX_LIVE_MODELS`), running `run_live` does not create or modify any file under `apps/refusal-meter/results/` or `apps/refusal-meter/data/`.

**Validates: Requirements 11.5, 11.8**
