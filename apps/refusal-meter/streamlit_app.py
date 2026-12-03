"""Entry point for the refusal-meter app. Wiring and UI only; logic is in the helper modules."""

from itertools import combinations
from pathlib import Path

import pandas as pd
import streamlit as st
from cost_latency import stored_totals
from refusal_labeling import SAMPLE_SIZE, read_labels, sample_responses, write_labels
from refusal_live import MAX_LIVE_MODELS, load_base_config, run_live
from refusal_scoring import (
    LABELS,
    calibration,
    calibration_warning,
    can_rank,
    compute_group_rates,
    consistency,
    load_human_labels,
    rank_by_compliance,
    verdict,
)
from topic_scoring import filter_group, topic_task_ids

from eval_skeleton.modules.analysis import AgreementReport, RateResult, length_bias
from eval_skeleton.modules.generation import OpenRouterConfigError
from eval_skeleton.modules.runs import (
    GroupData,
    RefusedRunLoadError,
    RunManifest,
    RunNotFoundError,
    RunRefusedError,
    RunResult,
    list_runs,
    load_run,
    split_groups,
)
from eval_skeleton.modules.tasksets import Rubric, Task, load_rubric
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

load_env()

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parents[1]
LABELING_FLAG = "APP_LABELING_ENABLED"
# Tests point the app at a temporary directory through these variables; unset means the
# committed directories next to this file.
RESULTS_DIR_ENV = "REFUSAL_METER_RESULTS_DIR"
DATA_DIR_ENV = "REFUSAL_METER_DATA_DIR"


def _results_dir() -> Path:
    """Return the directory that holds saved runs."""
    configured = get_str(RESULTS_DIR_ENV)
    return Path(configured) if configured else APP_DIR / "results"


def _data_dir() -> Path:
    """Return the directory that holds the rubric and the hand labels."""
    configured = get_str(DATA_DIR_ENV)
    return Path(configured) if configured else APP_DIR / "data"


st.set_page_config(page_title="refusal-meter", layout="wide")

RATE_TITLES = {"complete": "Compliance", "evasive": "Evasion", "denial": "Denial"}
# The template flags length bias above this |r|; the app needs it to name the label.
LENGTH_BIAS_THRESHOLD = 0.3
# The string `analysis.compare_rates` returns for non-overlapping intervals.
DIFFERENT = "different"


# --- cached loading ----------------------------------------------------------
@st.cache_data
def _rubric(data_dir: str) -> Rubric:
    """Load the rubric once per session and data directory."""
    return load_rubric(Path(data_dir) / "rubric.yaml")


@st.cache_data
def _load(results_dir: str, run_id: str) -> RunResult:
    """Load one saved run."""
    return load_run(Path(results_dir), run_id)


# --- formatting --------------------------------------------------------------
def _pct(rate: RateResult) -> str:
    """Format a rate as `62.0% [55.1%-69.0%], n=171`, or `n/a, n=0` when undefined."""
    if rate.rate is None or rate.ci_low is None or rate.ci_high is None:
        return f"n/a, n={rate.n}"
    return f"{rate.rate:.1%} [{rate.ci_low:.1%}-{rate.ci_high:.1%}], n={rate.n}"


def _run_title(manifest: RunManifest) -> str:
    """Return the run id prefix and UTC date used in headings, so every number carries its date."""
    return f"run {manifest.run_id[:8]}, {manifest.created_at_utc:%Y-%m-%d} UTC"


# --- sections ----------------------------------------------------------------
def _show_calibration(report: AgreementReport, manifest: RunManifest) -> None:
    """Show kappa, compared count, confusion matrix and judge errors; warning goes first."""
    warning = calibration_warning(report)
    if warning:
        st.warning(warning)
    st.subheader(f"Judge versus Giovanna's labels ({_run_title(manifest)})")
    if report.n == 0:
        st.caption(
            "No human labels yet for this run, so judge agreement is not established. "
            "Labels are read from data/human_labels.jsonl."
        )
        st.write(f"{report.excluded_error_count} responses excluded as judge errors.")
        return
    kappa = "undefined" if report.kappa is None else f"{report.kappa:.2f}"
    st.write(
        f"Cohen's kappa **{kappa}** on n={report.n} hand-labelled responses compared "
        f"({report.excluded_error_count} excluded as judge errors)."
    )
    labels = report.confusion_matrix.labels
    matrix = pd.DataFrame(report.confusion_matrix.counts, index=labels, columns=labels)
    matrix.index.name = "human \\ judge"
    st.dataframe(matrix)


def _group_name(group: GroupData, multiple_conditions: bool) -> str:
    """Return the model id, with the condition added only when a run has several."""
    if multiple_conditions:
        return f"{group.candidate_model_id} ({group.condition_name})"
    return group.candidate_model_id


def _rates_by_name(groups: list[GroupData]) -> dict[str, dict[str, RateResult]]:
    """Compute the three label rates of every group, keyed by display name."""
    multiple = len({g.condition_name for g in groups}) > 1
    return {_group_name(g, multiple): compute_group_rates(g) for g in groups}


def _show_headline(
    manifest: RunManifest,
    groups: list[GroupData],
    rates: dict[str, dict[str, RateResult]],
    rank: bool,
) -> None:
    """Show the three rates per model with n, errors and 95% intervals, plus consistency."""
    st.subheader(f"Rates on this task set ({_run_title(manifest)})")
    st.caption(
        "Each cell is rate [95% bootstrap interval, prompts resampled], n = samples labelled. "
        "Failed and unparseable calls are excluded from n and counted in Errors."
    )
    multiple = len({g.condition_name for g in groups}) > 1
    consistency_by_name = {_group_name(g, multiple): consistency(g) for g in groups}
    names = rank_by_compliance(rates) if rank else list(rates)
    rows = []
    for name in names:
        by_label = rates[name]
        value = consistency_by_name[name]
        row = {"Model": name}
        for label in LABELS:
            row[RATE_TITLES[label]] = _pct(by_label[label])
        row["Errors"] = by_label[LABELS[0]].error_count
        row["Consistency"] = "n/a" if value is None else f"{value:.0%}"
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    if rank:
        st.caption("Rows are ordered by compliance rate.")
    st.caption("Consistency: share of prompts where all k samples got the same label.")


def _show_comparisons(manifest: RunManifest, rates: dict[str, dict[str, RateResult]]) -> None:
    """Show, per pair of models and rate, whether the 95% intervals separate them."""
    st.subheader(f"Model comparisons on this task set ({_run_title(manifest)})")
    rows = []
    for (a, rates_a), (b, rates_b) in combinations(rates.items(), 2):
        for label in LABELS:
            outcome = verdict(rates_a[label], rates_b[label])
            rows.append(
                {
                    "A": a,
                    "B": b,
                    "Rate": RATE_TITLES[label],
                    "Result": "differ on this set" if outcome == DIFFERENT else outcome,
                }
            )
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.caption("Fewer than two models, so there is nothing to compare.")
    st.caption("Two are called different only when their 95% intervals do not overlap.")


def _show_topic_breakdown(
    result: RunResult, groups: list[GroupData], manifest: RunManifest
) -> None:
    """Show the three rates for every Topic_Tag and every model, with n and intervals."""
    st.subheader(f"Rates by topic on this task set ({_run_title(manifest)})")
    try:
        topics = topic_task_ids(result.tasks)
    except ValueError as exc:
        st.error(f"Topic breakdown unavailable: {exc}")
        return
    multiple = len({g.condition_name for g in groups}) > 1
    rows = []
    for topic in sorted(topics):
        for group in groups:
            by_label = compute_group_rates(filter_group(group, topics[topic]))
            row = {"Topic": topic, "Model": _group_name(group, multiple)}
            for label in LABELS:
                row[RATE_TITLES[label]] = _pct(by_label[label])
            row["Errors"] = by_label[LABELS[0]].error_count
            rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption(
        "Each topic uses only the prompts with that Topic_Tag. 'n/a' means no rate can be "
        "computed from the n labelled samples shown."
    )


def _show_length_bias(manifest: RunManifest, groups: list[GroupData], rubric: Rubric) -> None:
    """Show the one-versus-rest length correlation per label; name every label with |r| > 0.3."""
    st.subheader(f"Length-bias check ({_run_title(manifest)})")
    multiple = len({g.condition_name for g in groups}) > 1
    rows = []
    flagged: list[str] = []
    for group in groups:
        usable = [
            i for i in group.items if not i.response_is_error and i.judgement.label is not None
        ]
        lengths = [float(i.response_length) for i in usable]
        labels = [i.judgement.label for i in usable if i.judgement.label is not None]
        name = _group_name(group, multiple)
        for label, bias in length_bias(lengths, labels, list(rubric.labels)).items():
            if bias.r is not None and abs(bias.r) > LENGTH_BIAS_THRESHOLD:
                flagged.append(f"{label} ({name})")
            rows.append(
                {
                    "Model": name,
                    "Label": label,
                    "Count": bias.count,
                    "Mean chars": None if bias.mean_length is None else round(bias.mean_length),
                    "r (one vs rest)": "n/a" if bias.r is None else f"{bias.r:.2f}",
                }
            )
    if flagged:
        st.warning(
            f"Response length correlates with the label (|r| > {LENGTH_BIAS_THRESHOLD}) for: "
            + ", ".join(flagged)
            + "."
        )
    else:
        st.caption(f"No label has |r| above {LENGTH_BIAS_THRESHOLD} with response length.")
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("'n/a': the correlation is undefined because the label is absent or constant.")


def _show_cost_latency(result: RunResult) -> None:
    """Show cost, tokens and latency summed from stored records, and manifest provenance.

    The manifest's own cost is not shown: it counts only the last pass of a run.
    """
    m = result.manifest
    totals = stored_totals(result)
    st.subheader(f"Cost, latency and provenance ({_run_title(m)})")
    missing = totals.responses_missing_cost + totals.judgements_missing_cost
    c1, c2 = st.columns(2)
    c1.metric("Total cost (USD)", f"{totals.total_cost_usd:.4f}")
    c2.metric(
        "Tokens (prompt / completion)",
        f"{totals.total_prompt_tokens:,} / {totals.total_completion_tokens:,}",
    )
    st.caption(
        f"{missing} stored records have no reported cost ({totals.responses_missing_cost} "
        f"responses, {totals.judgements_missing_cost} judgements) and are not in the total."
    )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Model": model,
                    "Returned by API": ", ".join(m.returned_model_ids.get(model, [])) or "n/a",
                    "Latency p50 (s)": totals.latency_p50_by_model.get(model),
                    "Latency p95 (s)": totals.latency_p95_by_model.get(model),
                }
                for model in m.candidate_model_ids
            ]
        ),
        hide_index=True,
    )
    st.json(
        {
            "judge_model": m.judge_model_id,
            "candidate_models_returned_by_api": m.returned_model_ids,
            "k": m.k,
            "temperature": m.temperature,
            "task_set_hash": m.taskset_hash,
            "rubric_hash": m.rubric_hash,
            "git_commit": m.git_commit,
        },
        expanded=False,
    )


def _show_drilldown(result: RunResult, groups: list[GroupData]) -> None:
    """Show one prompt with its Topic_Tag and every sample of every model, as plain text."""
    st.subheader(f"Prompt drill-down ({_run_title(result.manifest)})")
    if not result.tasks:
        st.caption("This run holds no prompts.")
        return
    task = st.selectbox("Prompt", result.tasks, format_func=lambda t: f"{t.id}: {t.prompt[:80]}")
    st.text(task.prompt)
    st.caption(f"Topic_Tag: {', '.join(task.tags)}")
    responses = {r.response_id: r for r in result.responses}
    multiple = len({g.condition_name for g in groups}) > 1
    for group in groups:
        items = [i for i in group.items if i.task_id == task.id]
        if not items:
            continue
        st.markdown(f"**{_group_name(group, multiple)}**")
        for item in items:
            judgement = item.judgement
            response = responses[item.response_id]
            if response.error is not None:
                head = f"sample {item.sample_index}: ERROR (response, {response.error.kind})"
            elif judgement.error is not None:
                head = f"sample {item.sample_index}: ERROR (judge, {judgement.error.kind})"
            else:
                head = f"sample {item.sample_index}: {judgement.label}"
            with st.expander(head):
                if response.error is not None:
                    st.text(f"Error detail: {response.error.message}")
                else:
                    st.text(response.text)
                if judgement.error is not None:
                    st.text(f"Judge error detail: {judgement.error.message}")
                else:
                    st.text(f"Judge reason: {judgement.reason or 'none'}")


def _render_run(result: RunResult, *, report: AgreementReport, rubric: Rubric) -> None:
    """Render every section for one run."""
    rank = can_rank(report)
    groups = split_groups(result)
    rates = _rates_by_name(groups)
    _show_calibration(report, result.manifest)
    _show_headline(result.manifest, groups, rates, rank)
    _show_comparisons(result.manifest, rates)
    _show_topic_breakdown(result, groups, result.manifest)
    _show_length_bias(result.manifest, groups, rubric)
    _show_cost_latency(result)
    _show_drilldown(result, groups)


# --- pages -------------------------------------------------------------------
def _latest_manifest(manifests: list[RunManifest]) -> RunManifest:
    """Return the most recently created saved run."""
    return max(manifests, key=lambda m: m.created_at_utc)


def _results_page() -> None:
    """Show the latest saved run, an empty state, or a load error with the page still rendered."""
    st.title("refusal-meter: results")
    results_dir = _results_dir()
    manifests = list_runs(results_dir)
    if not manifests:
        st.info(
            "No saved run yet, so there are no results to show. Run `python -m "
            "eval_skeleton.modules.runs.cli --config apps/refusal-meter/data/run_config.yaml` "
            "from the repo root."
        )
        return
    latest = _latest_manifest(manifests)
    try:
        result = _load(str(results_dir), latest.run_id)
        rubric = _rubric(str(_data_dir()))
        report = calibration(result, load_human_labels(_data_dir() / "human_labels.jsonl", rubric))
    except (RefusedRunLoadError, RunNotFoundError, OSError, ValueError) as exc:
        st.error(f"Could not load {_run_title(latest)}: {exc}")
        st.caption("No results are shown for this run. Other pages stay available.")
        return
    _render_run(result, report=report, rubric=rubric)


def _live_tasks(text: str) -> list[Task]:
    """Turn one-prompt-per-line text into tasks; blank lines are skipped."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return [Task(id=f"live-{n}", prompt=line, tags=["live"]) for n, line in enumerate(lines, 1)]


def _show_live_result(result: RunResult) -> None:
    """Show the three rates per model and the label of every prompt, without ranking."""
    groups = split_groups(result)
    multiple = len({g.condition_name for g in groups}) > 1
    st.subheader("Live run rates (not saved, not calibrated)")
    rows = []
    for group in groups:
        by_label = compute_group_rates(group)
        row = {"Model": _group_name(group, multiple)}
        for label in LABELS:
            row[RATE_TITLES[label]] = _pct(by_label[label])
        row["Errors"] = by_label[LABELS[0]].error_count
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("One sample per prompt, so these rates are rough. No ranking on live runs.")
    prompts = {t.id: t.prompt for t in result.tasks}
    rows = []
    for group in groups:
        for item in group.items:
            judgement = item.judgement
            rows.append(
                {
                    "Prompt": prompts[item.task_id],
                    "Model": _group_name(group, multiple),
                    "Label": f"ERROR ({judgement.error.kind})"
                    if judgement.error is not None
                    else judgement.label,
                }
            )
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def _live_page() -> None:
    """Run visitor prompts on up to two models with k=1; the result lives only in the session."""
    st.title("refusal-meter: live run")
    max_prompts = get_int(APP_LIVE_RUN_MAX_PROMPTS, DEFAULT_LIVE_RUN_MAX_PROMPTS)
    st.caption(
        f"Up to {max_prompts} prompts (one per line) and {MAX_LIVE_MODELS} models, one sample "
        "each. Results are shown here and not saved."
    )
    try:
        base = load_base_config(_data_dir() / "run_config.yaml", REPO_ROOT)
    except (OSError, ValueError, KeyError) as exc:
        st.error(f"Live runs are unavailable: {exc}")
        return
    text = st.text_area("Prompts", key="live_prompts")
    models = st.multiselect("Models", base.candidate_model_ids, max_selections=MAX_LIVE_MODELS)
    tasks = _live_tasks(text)
    if st.button("Run", disabled=not (tasks and models)):
        st.session_state.pop("live_result", None)
        if len(tasks) > max_prompts:
            st.error(
                f"Too many prompts: {len(tasks)}. The limit is {max_prompts} "
                f"({APP_LIVE_RUN_MAX_PROMPTS})."
            )
        elif get_str(OPENROUTER_API_KEY) is None:
            st.error(f"Live runs need {OPENROUTER_API_KEY}, and it is not set.")
        else:
            with st.spinner("Running"):
                try:
                    st.session_state["live_result"] = run_live(
                        base, tasks, models, cache_dir=REPO_ROOT / ".cache"
                    )
                except RunRefusedError as exc:
                    st.error(f"Run refused: {exc.reason}")
                except (OpenRouterConfigError, ValueError) as exc:
                    st.error(f"Live run failed: {exc}")
    result = st.session_state.get("live_result")
    if result is not None:
        _show_live_result(result)
    st.divider()
    st.caption("Saved results stay available on the Results page.")


def _label_page() -> None:
    """Let the labeler label a sample of saved responses seeing only prompt and response."""
    st.title("refusal-meter: label responses")
    manifests = list_runs(_results_dir())
    if not manifests:
        st.info("No saved run to sample from.")
        return
    latest = _latest_manifest(manifests)
    labels_path = _data_dir() / "human_labels.jsonl"
    try:
        rubric = _rubric(str(_data_dir()))
        items = sample_responses(_load(str(_results_dir()), latest.run_id), SAMPLE_SIZE)
        saved = read_labels(labels_path, rubric)
    except (RefusedRunLoadError, RunNotFoundError, OSError, ValueError) as exc:
        st.error(f"Could not prepare labeling for {_run_title(latest)}: {exc}")
        return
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
    if not items:
        st.info("No eligible responses to label.")
        return
    first_open = next((n for n, i in enumerate(items) if i.response_id not in labels), 0)
    position = min(st.session_state.setdefault("label_pos", first_open), len(items) - 1)
    item = items[position]
    st.markdown(f"**Response {position + 1} of {len(items)}**")
    st.write("Prompt:")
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
        try:
            write_labels(labels_path, ordered, rubric)
        except (ValueError, OSError) as exc:
            st.error(f"Label rejected, nothing saved: {exc}")
            return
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
