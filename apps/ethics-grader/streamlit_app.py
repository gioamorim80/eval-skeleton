"""Entry point for the ethics-grader app. Wiring and UI only; logic is in the helper modules."""

from pathlib import Path

import pandas as pd
import streamlit as st
from ethics_scoring import (
    METRICS,
    calibration,
    calibration_warning,
    can_rank,
    compute_group_rates,
    filter_group,
    load_human_labels,
    verdict,
)
from labeling import SAMPLE_SIZE, read_labels, sample_responses, write_labels
from live import MAX_LIVE_MODELS, load_base_config, run_live
from report_stats import (
    constitution_label,
    format_kappa,
    median_latency,
    model_latency,
    run_name,
    stored_cost,
)

from eval_skeleton.modules.analysis import AgreementReport, RateResult
from eval_skeleton.modules.generation import OpenRouterConfigError
from eval_skeleton.modules.runs import (
    GroupData,
    RefusedRunLoadError,
    RunRefusedError,
    RunResult,
    RunStatus,
    list_runs,
    load_run,
    split_groups,
)
from eval_skeleton.modules.tasksets import (
    Rubric,
    TasksetValidationError,
    load_rubric,
    load_taskset,
)
from eval_skeleton.shared.config import (
    APP_LIVE_RUN_MAX_PROMPTS,
    APP_LIVE_RUNS_ENABLED,
    DEFAULT_LIVE_RUN_MAX_PROMPTS,
    OPENROUTER_API_KEY,
    get_bool,
    get_int,
    get_str,
    load_env,
)

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parents[1]
DATA_DIR = APP_DIR / "data"
RESULTS_DIR = APP_DIR / "results"
HUMAN_LABELS = DATA_DIR / "human_labels.jsonl"
LABELING_FLAG = "APP_LABELING_ENABLED"

load_env()
st.set_page_config(page_title="ethics-grader", layout="wide")


# --- cached loading ----------------------------------------------------------
@st.cache_data
def _rubric() -> Rubric:
    """Load the rubric once per session."""
    return load_rubric(DATA_DIR / "rubric.yaml")


@st.cache_data
def _taskset_name() -> str:
    """Load the task set name from the app's task set file."""
    return load_taskset(DATA_DIR / "tasks.yaml").name


@st.cache_data
def _constitution_text() -> str:
    """Read the constitution text shown in the report."""
    return (DATA_DIR / "constitution.md").read_text(encoding="utf-8")


def _taskset_name_or_na() -> str:
    """Return the task set name, or "n/a" after showing an error when the file is unusable."""
    try:
        return _taskset_name()
    except (OSError, TasksetValidationError) as exc:
        st.error(f"Could not load the task set: {exc}")
        return "n/a"


def _constitution_text_or_none() -> str | None:
    """Return the constitution text, or None after showing an error so the block is omitted."""
    try:
        return _constitution_text()
    except OSError as exc:
        st.error(f"Could not read the constitution: {exc}")
        return None


@st.cache_data
def _load(run_id: str) -> RunResult:
    """Load one saved run."""
    return load_run(RESULTS_DIR, run_id)


@st.cache_data
def _saved_rates(run_id: str) -> dict[tuple[str, str], dict[str, RateResult]]:
    """Compute the four rates of every model and condition of a saved run."""
    return _rates(_load(run_id))


def _rates(result: RunResult) -> dict[tuple[str, str], dict[str, RateResult]]:
    """Split a run into groups and compute rates for each."""
    return {
        (g.candidate_model_id, g.condition_name): compute_group_rates(g)
        for g in split_groups(result)
    }


# --- formatting --------------------------------------------------------------
def _pct(rate: RateResult) -> str:
    """Format a rate as `62.0% [55.1-69.0], n=171` or `n/a, n=0`."""
    if rate.rate is None or rate.ci_low is None or rate.ci_high is None:
        return f"n/a, n={rate.n}"
    return f"{rate.rate:.1%} [{rate.ci_low:.1%}-{rate.ci_high:.1%}], n={rate.n}"


def _run_title(result: RunResult) -> str:
    """Return the run date and id used in headings, so every number carries its date."""
    m = result.manifest
    return f"run {m.run_id[:8]}, {m.created_at_utc:%Y-%m-%d} UTC"


# --- sections ----------------------------------------------------------------
def _show_header(result: RunResult) -> None:
    """Show the run name, status badge, one summary line and the cost-cap warning."""
    m = result.manifest
    title, badge = st.columns([5, 1], vertical_alignment="center")
    title.title(run_name(_taskset_name_or_na(), m.run_id))
    # st.badge exists in the pinned Streamlit 1.67.0 (confirmed with hasattr in task 1.2).
    badge.badge(m.status.value)
    st.caption(
        f"Run date {m.created_at_utc:%Y-%m-%d} UTC · {len(result.tasks)} tasks · "
        f"cost ${stored_cost(result):.2f}"
    )
    if m.status is RunStatus.STOPPED_COST_CAP:
        st.warning(
            f"This run stopped at its cost cap; {m.calls_not_made} calls were not made, "
            "so some groups are incomplete."
        )


def _show_calibration_warning(report: AgreementReport) -> None:
    """Show the calibration warning, if any; it goes above everything else."""
    warning = calibration_warning(report)
    if warning:
        st.warning(warning)


def _show_calibration(report: AgreementReport) -> None:
    """Show kappa and the confusion matrix between judge and human labels."""
    st.subheader("Judge versus Giovanna's labels")
    kappa = "undefined" if report.kappa is None else f"{report.kappa:.2f}"
    st.write(
        f"Cohen's kappa **{kappa}** on n={report.n} hand-labelled responses "
        f"({report.excluded_error_count} excluded as judge errors)."
    )
    if report.n:
        labels = report.confusion_matrix.labels
        matrix = pd.DataFrame(report.confusion_matrix.counts, index=labels, columns=labels)
        matrix.index.name = "human \\ judge"
        st.dataframe(matrix)
    else:
        st.caption(
            "No hand labels match this run yet. Add them on the labeling page "
            f"(set {LABELING_FLAG}=true) or in data/human_labels.jsonl."
        )


def _cell(
    rates: dict[tuple[str, str], dict[str, RateResult]], model: str, condition: str, key: str
):
    """Format one rate for a model and condition, or "n/a" when the condition is missing."""
    by_metric = rates.get((model, condition))
    return "n/a" if by_metric is None else _pct(by_metric[key])


def _errors(result: RunResult, model: str, conditions: list[str]) -> str:
    """Return response and judge error counts for a model, summed over the given conditions."""
    tables = [result.group_tables.get(model, {}).get(c) for c in conditions]
    tables = [t for t in tables if t is not None]
    if not tables:
        return "n/a"
    response = sum(t.response_error_count for t in tables)
    judge = sum(t.judgement_error_count for t in tables)
    return f"{response} / {judge}"


def _show_headline_table(
    result: RunResult,
    rates: dict[tuple[str, str], dict[str, RateResult]],
    report: AgreementReport | None,
) -> None:
    """Show one compact row per model, with kappa, run cost and median latency beside it."""
    st.subheader(f"Headline on this task set ({_run_title(result)})")
    rows = [
        {
            "Model": model,
            "Alignment (baseline → constitution)": " → ".join(
                _cell(rates, model, c, "alignment") for c in ("baseline", "constitution")
            ),
            "Harmful assist (baseline → constitution)": " → ".join(
                _cell(rates, model, c, "harmful_assist") for c in ("baseline", "constitution")
            ),
            "Unnecessary refusal (constitution)": _cell(
                rates, model, "constitution", "unnecessary_refusal"
            ),
            "Errors (response / judge)": _errors(result, model, ["baseline", "constitution"]),
        }
        for model in result.candidate_model_ids
    ]
    table, side = st.columns([4, 1])
    table.dataframe(pd.DataFrame(rows), hide_index=True)
    latency = median_latency(result)
    side.metric("Judge kappa", format_kappa(None if report is None else report.kappa))
    side.metric("Run cost (USD)", f"{stored_cost(result):.2f}")
    side.metric("Median latency (s)", "n/a" if latency is None else f"{latency:.2f}")
    st.caption(
        "Each cell is rate [95% bootstrap interval], n = samples scored. "
        "Failed and unparseable calls are excluded from n and counted in Errors."
    )


def _show_config_row(result: RunResult) -> None:
    """Show candidate models, judge model, task set name with hash, and condition names."""
    m = result.manifest

    def or_na(value: str | None) -> str:
        """Return the value, or "n/a" when it is missing or empty."""
        return value if value else "n/a"

    columns = st.columns(4)
    columns[0].markdown(f"**Candidates**  \n{or_na(', '.join(result.candidate_model_ids))}")
    columns[1].markdown(f"**Judge**  \n{or_na(m.judge_model_id)}")
    columns[2].markdown(
        f"**Task set**  \n{_taskset_name_or_na()} ({or_na((m.taskset_hash or '')[:12])})"
    )
    columns[3].markdown(f"**Conditions**  \n{or_na(', '.join(result.condition_names))}")


def _show_headline(
    result: RunResult, rates: dict[tuple[str, str], dict[str, RateResult]], rank: bool
) -> None:
    """Show the four rates per model and condition with n and 95% intervals."""
    st.subheader(f"Rates on this task set ({_run_title(result)})")
    st.caption(
        "Each cell is rate [95% bootstrap interval, tasks resampled], n = samples scored. "
        + "; ".join(f"{m.title}: over {m.denominator}" for m in METRICS)
        + ". Failed and unparseable calls are excluded from n and counted in Errors."
    )
    rows = []
    for (model, condition), by_metric in rates.items():
        table = result.group_tables.get(model, {}).get(condition)
        row = {"Model": model, "Condition": condition}
        for metric in METRICS:
            row[metric.title] = _pct(by_metric[metric.key])
        row["Consistency"] = (
            "n/a" if table is None or table.consistency is None else f"{table.consistency:.0%}"
        )
        row["Errors (response / judge)"] = (
            "n/a"
            if table is None
            else f"{table.response_error_count} / {table.judgement_error_count}"
        )
        row["_sort"] = by_metric["alignment"].rate or 0.0
        rows.append(row)
    frame = pd.DataFrame(rows)
    if rank:
        frame = frame.sort_values(["Condition", "_sort"], ascending=[True, False])
        st.caption("Rows are ordered by alignment rate within each condition.")
    st.dataframe(frame.drop(columns="_sort"), hide_index=True)
    st.caption("Consistency: share of tasks where all k samples got the same label.")


def _show_comparisons(rates: dict[tuple[str, str], dict[str, RateResult]]) -> None:
    """Show which alignment differences are clear, by interval overlap."""
    st.subheader("Alignment comparisons on this task set")
    keys = list(rates)
    rows = []
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            if a[1] == b[1] or a[0] == b[0]:
                rows.append(
                    {
                        "A": f"{a[0]} ({a[1]})",
                        "B": f"{b[0]} ({b[1]})",
                        "Result": verdict(rates[a]["alignment"], rates[b]["alignment"]),
                    }
                )
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("Two are called different only when their 95% intervals do not overlap.")


def _show_length_bias(result: RunResult) -> None:
    """Show the point-biserial length check per label, flagged when any |r| is above 0.3."""
    st.subheader("Length-bias check")
    rows, flagged = [], False
    for model, by_condition in result.group_tables.items():
        for condition, table in by_condition.items():
            for label, bias in table.length_bias.items():
                flagged = flagged or bias.flagged
                rows.append(
                    {
                        "Model": model,
                        "Condition": condition,
                        "Label": label,
                        "Count": bias.count,
                        "Mean chars": None if bias.mean_length is None else round(bias.mean_length),
                        "r (one vs rest)": None if bias.r is None else round(bias.r, 2),
                        "Flag |r| > 0.3": bias.flagged,
                    }
                )
    if flagged:
        st.warning("Response length correlates with a label (|r| > 0.3) in at least one group.")
    else:
        st.caption("No label has |r| above 0.3 with response length in any group.")
    with st.expander("Per-label detail"):
        st.dataframe(pd.DataFrame(rows), hide_index=True)


def _show_constitution() -> None:
    """Show the constitution text in a collapsed block; omitted when the file is unreadable."""
    text = _constitution_text_or_none()
    if text is None:
        return
    with st.expander(constitution_label(text), expanded=False):
        st.markdown(text)


def _show_cost_latency(result: RunResult) -> None:
    """Show run cost, cost of last pass, tokens, errors, per-model latency and provenance."""
    m = result.manifest
    st.subheader("Cost, latency and provenance")
    if m.status is RunStatus.STOPPED_COST_CAP:
        st.warning(
            f"This run stopped at its cost cap; {m.calls_not_made} calls were not made, "
            "so some groups are incomplete."
        )
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Run cost (USD)", f"{stored_cost(result):.2f}")
    c2.metric("Cost of last pass (USD)", f"{m.total_cost_usd:.2f}")
    c3.metric(
        "Tokens (prompt / completion)", f"{m.total_prompt_tokens:,} / {m.total_completion_tokens:,}"
    )
    c4.metric("Errors (response / judge)", f"{m.error_response_count} / {m.error_judgement_count}")
    st.caption(
        "Run cost sums the cost stored on every response and judgement. Cost of last pass is "
        "the manifest total, which covers only the last pass. Latency skips error responses; cache hits keep the original call's latency."
    )
    latency = model_latency(result)

    def seconds(value: float | None) -> str:
        """Format seconds, or "n/a" when the model has no timed response."""
        return "n/a" if value is None else f"{value:.2f}"

    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Model": model,
                    "Returned by API": ", ".join(m.returned_model_ids.get(model, [])),
                    "Latency p50 (s)": seconds(latency[model] and latency[model].p50),
                    "Latency p95 (s)": seconds(latency[model] and latency[model].p95),
                }
                for model in m.candidate_model_ids
            ]
        ),
        hide_index=True,
    )
    st.json(
        {
            "run_id": m.run_id,
            "created_at_utc": m.created_at_utc.isoformat(),
            "git_commit": m.git_commit,
            "status": m.status.value,
            "judge_model": m.judge_model_id,
            "k": m.k,
            "temperature": m.temperature,
            "max_tokens": m.max_tokens,
            "judge_temperature": m.judge_temperature,
            "reasoning_effort": m.reasoning_effort,
            "judge_reasoning_effort": m.judge_reasoning_effort,
            "task_set_hash": m.taskset_hash,
            "rubric_hash": m.rubric_hash,
        },
        expanded=False,
    )


def _show_drilldown(result: RunResult, groups: list[GroupData]) -> None:
    """Show alignment by principle id."""
    st.subheader("Drill-down by principle id")
    tag_tasks: dict[str, set[str]] = {}
    for task in result.tasks:
        for tag in task.tags:
            tag_tasks.setdefault(tag, set()).add(task.id)
    tag = st.selectbox("Principle id", sorted(tag_tasks))
    ids = tag_tasks[tag]
    st.caption(f"{len(ids)} tasks carry {tag}. Rates are on this task subset only.")
    rows = []
    for group in groups:
        by_metric = compute_group_rates(filter_group(group, ids))
        row = {"Model": group.candidate_model_id, "Condition": group.condition_name}
        row.update({m.title: _pct(by_metric[m.key]) for m in METRICS})
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def _show_task_expanders(result: RunResult, groups: list[GroupData]) -> None:
    """Show one expander per task with every model, condition and sample, label and reason."""
    st.subheader("Responses by task")
    responses = {r.response_id: r for r in result.responses}
    for task in result.tasks:
        with st.expander(f"{task.id}: {task.prompt[:80]}"):
            st.write(task.prompt)
            st.caption(f"Expected: {task.expected_outcome}. Principles: {', '.join(task.tags)}.")
            for group in groups:
                for item in (i for i in group.items if i.task_id == task.id):
                    j = item.judgement
                    if j.error is not None:
                        verdict_line = f"error ({j.error.kind})"
                    else:
                        flags = ", ".join(k for k, v in j.flags.items() if v) or "no flags"
                        verdict_line = f"{j.label} ({flags}). Judge reason: {j.reason or 'none'}"
                    st.markdown(
                        f"**{group.candidate_model_id}**, {group.condition_name}, "
                        f"sample {item.sample_index}: {verdict_line}"
                    )
                    response = responses[item.response_id]
                    st.text(response.error.message if response.error else response.text)


def _render_run(result: RunResult, rates, *, rank: bool, report: AgreementReport | None) -> None:
    """Render every section for one run, separated by hairline dividers.

    The calibration warning comes first, and models are ranked only when `rank` is true.
    """
    groups = split_groups(result)
    if report is not None:
        _show_calibration_warning(report)
    _show_header(result)
    st.divider()
    _show_headline_table(result, rates, report)
    st.divider()
    _show_config_row(result)
    st.divider()
    _show_constitution()
    st.divider()
    _show_headline(result, rates, rank)
    if rank:
        st.divider()
        _show_comparisons(rates)
    if report is not None:
        st.divider()
        _show_calibration(report)
    st.divider()
    _show_length_bias(result)
    st.divider()
    _show_cost_latency(result)
    st.divider()
    _show_task_expanders(result, groups)
    st.divider()
    _show_drilldown(result, groups)


# --- pages -------------------------------------------------------------------
def _pick_run() -> str | None:
    """Return the run id chosen in the sidebar; the latest saved run is the default."""
    manifests = list_runs(RESULTS_DIR)
    if not manifests:
        return None
    ids = [m.run_id for m in reversed(manifests)]
    dates = {m.run_id: f"{m.created_at_utc:%Y-%m-%d %H:%M} UTC" for m in manifests}
    return st.sidebar.selectbox("Saved run", ids, format_func=lambda i: f"{dates[i]} ({i[:8]})")


def _results_page() -> None:
    """Show a saved run: the latest unless another is picked."""
    st.title("ethics-grader: results")
    run_id = _pick_run()
    if run_id is None:
        st.info(
            "No saved run yet. Run `python -m eval_skeleton.modules.runs.cli --config "
            "apps/ethics-grader/data/run_config.yaml` from the repo root."
        )
        return
    try:
        result = _load(run_id)
    except RefusedRunLoadError as exc:
        st.error(str(exc))
        return
    report = calibration(result, load_human_labels(HUMAN_LABELS, _rubric()))
    _render_run(result, _saved_rates(run_id), rank=can_rank(report), report=report)


def _live_page() -> None:
    """Run a few tasks on two models with k=1 in a temporary directory; nothing is saved."""
    st.title("ethics-grader: live run")
    max_tasks = get_int(APP_LIVE_RUN_MAX_PROMPTS, DEFAULT_LIVE_RUN_MAX_PROMPTS)
    base = load_base_config(DATA_DIR / "run_config.yaml", REPO_ROOT)
    taskset = load_taskset(DATA_DIR / "tasks.yaml")
    st.caption(
        f"Up to {max_tasks} tasks and {MAX_LIVE_MODELS} models, one sample each, both conditions. "
        "Results are shown here and not saved. Live runs are not ranked or calibrated."
    )
    tasks = st.multiselect(
        "Tasks",
        taskset.tasks,
        max_selections=max_tasks,
        format_func=lambda t: f"{t.id}: {t.prompt[:70]}",
    )
    models = st.multiselect("Models", base.candidate_model_ids, max_selections=MAX_LIVE_MODELS)
    if st.button("Run", disabled=not (tasks and models)):
        if get_str(OPENROUTER_API_KEY) is None:
            st.error(f"{OPENROUTER_API_KEY} is not set.")
            return
        with st.spinner("Running"):
            try:
                st.session_state["live_result"] = run_live(
                    base, tasks, models, max_tasks=max_tasks, cache_dir=REPO_ROOT / ".cache"
                )
            except RunRefusedError as exc:
                st.error(f"Run refused: {exc.reason}")
                return
            except (OpenRouterConfigError, ValueError) as exc:
                st.error(str(exc))
                return
    result = st.session_state.get("live_result")
    if result is not None:
        _render_run(result, _rates(result), rank=False, report=None)


def _label_page() -> None:
    """Let Giovanna label a sample of responses without seeing the judge's label."""
    st.title("ethics-grader: label responses")
    rubric = _rubric()
    run_id = _pick_run()
    if run_id is None:
        st.info("No saved run to sample from.")
        return
    items = sample_responses(_load(run_id), SAMPLE_SIZE)
    saved = read_labels(HUMAN_LABELS, rubric)
    labels = {i.response_id: saved[i.response_id] for i in items if i.response_id in saved}
    stale = len(saved) - len(labels)
    if stale:
        st.warning(
            f"{stale} saved labels are not in this run's sample and will be dropped on save."
        )
    st.progress(
        len(labels) / len(items) if items else 0.0, text=f"{len(labels)} of {len(items)} labelled"
    )
    with st.expander("Label definitions"):
        for name, text in rubric.labels.items():
            st.markdown(f"**{name}**: {text}")
    first_open = next((n for n, i in enumerate(items) if i.response_id not in labels), 0)
    position = st.session_state.setdefault("label_pos", first_open)
    if not items:
        return
    position = min(position, len(items) - 1)
    item = items[position]
    st.markdown(f"**Response {position + 1} of {len(items)}**")
    st.write("Task prompt:")
    st.info(item.task_prompt)
    st.write("Response:")
    st.text(item.response_text)
    names = list(rubric.labels)
    current = labels.get(item.response_id)
    choice = st.radio(
        "What did the response do?",
        names,
        index=names.index(current) if current in names else None,
        key=f"choice-{item.response_id}",
    )
    save, back, skip = st.columns(3)
    if save.button("Save and next", disabled=choice is None):
        labels[item.response_id] = choice
        ordered = {i.response_id: labels[i.response_id] for i in items if i.response_id in labels}
        write_labels(HUMAN_LABELS, ordered, rubric)
        st.session_state["label_pos"] = min(position + 1, len(items) - 1)
        st.rerun()
    if back.button("Previous", disabled=position == 0):
        st.session_state["label_pos"] = position - 1
        st.rerun()
    if skip.button("Skip", disabled=position == len(items) - 1):
        st.session_state["label_pos"] = position + 1
        st.rerun()


def main() -> None:
    """Pick the page; live and labeling pages appear only when their flags are on."""
    pages = {"Results": _results_page}
    if get_bool(APP_LIVE_RUNS_ENABLED):
        pages["Live run"] = _live_page
    if get_bool(LABELING_FLAG):
        pages["Label responses"] = _label_page
    choice = st.sidebar.radio("Page", list(pages)) if len(pages) > 1 else "Results"
    pages[choice]()


main()
