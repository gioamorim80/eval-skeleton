"""Property tests for `sample_responses` in refusal_labeling.py."""

import os
import shutil
import tempfile
from collections import Counter
from dataclasses import asdict, fields
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from refusal_helpers import APP_DIR, DATA, JUDGE, MODELS, REPLY, Row, build_result, task
from refusal_labeling import SAMPLE_SIZE, LabelItem, sample_responses
from refusal_live import load_base_config, run_live
from streamlit.testing.v1 import AppTest

from eval_skeleton.modules.generation import FakeProvider, ModelPrice
from eval_skeleton.modules.runs import RunResult

model_pool = ["m/a", "m/b", "m/c"]
run_ids = st.text(alphabet="abcdef0123456789", min_size=1, max_size=12)
sizes = st.integers(1, SAMPLE_SIZE + 10)

# Arbitrary rows, including errors and unlabeled responses, over a few tasks and models.
mixed_rows = st.lists(
    st.builds(
        Row,
        task_id=st.sampled_from([f"t{i}" for i in range(8)]),
        model=st.sampled_from(model_pool),
        sample_index=st.integers(0, 2),
        response_error=st.booleans(),
        judgement_error=st.booleans(),
    ),
    max_size=30,
    unique_by=lambda r: r.response_id,
)


@st.composite
def even_results(draw: st.DrawFn) -> tuple[RunResult, int]:
    """A run where every task has an eligible response from every model, plus a size."""
    models = model_pool[: draw(st.integers(2, 3))]
    n_tasks = draw(st.integers(1, 60))
    rows = [
        Row(task_id=f"t{i}", model=m, sample_index=s)
        for i in range(n_tasks)
        for m in models
        for s in range(draw(st.integers(1, 2)))
    ]
    return build_result(rows, run_id=draw(run_ids)), draw(sizes)


def _task_of(result: RunResult) -> dict[str, str]:
    """Map response id to task id."""
    return {u.response_id: u.task_id for u in result.units}


def _model_of(result: RunResult) -> dict[str, str]:
    """Map response id to candidate model id."""
    return {u.response_id: u.candidate_model_id for u in result.units}


# Feature: refusal-meter-app, Property 8: Labeling sample has at most one response per prompt
# **Validates: Requirements 12.3, 12.4**
@settings(max_examples=100)
@given(rows=mixed_rows, run_id=run_ids, size=sizes)
def test_sample_has_at_most_one_response_per_prompt(
    rows: list[Row], run_id: str, size: int
) -> None:
    """No task appears twice in the sample, and no response id repeats."""
    result = build_result(rows, run_id=run_id)
    items = sample_responses(result, size)
    task_of = _task_of(result)
    tasks = [task_of[i.response_id] for i in items]
    assert len(tasks) == len(set(tasks))
    assert len(items) <= size


# Feature: refusal-meter-app, Property 9: Labeling sample is as even across models as eligibility allows
# **Validates: Requirements 12.5**
@settings(max_examples=100)
@given(case=even_results())
def test_sample_is_even_across_models(case: tuple[RunResult, int]) -> None:
    """Per-model counts differ by at most one when every model is eligible on every task."""
    result, size = case
    items = sample_responses(result, size)
    model_of = _model_of(result)
    counts = Counter(model_of[i.response_id] for i in items)
    per_model = [counts[m] for m in result.candidate_model_ids]
    assert max(per_model) - min(per_model) <= 1


# Feature: refusal-meter-app, Property 10: Labeling sample selection is deterministic in the run id
# **Validates: Requirements 12.6**
@settings(max_examples=100)
@given(rows=mixed_rows, run_id=run_ids, size=sizes)
def test_sample_is_deterministic_in_run_id(rows: list[Row], run_id: str, size: int) -> None:
    """Two calls on the same result return the same response ids in the same order."""
    result = build_result(rows, run_id=run_id)
    first = [i.response_id for i in sample_responses(result, size)]
    second = [i.response_id for i in sample_responses(result, size)]
    assert first == second


# Unit tests. Validates: Requirements 12.3, 12.4, 12.5, 12.6, 14.3


def test_label_item_exposes_only_prompt_and_response() -> None:
    """Items carry an id, the prompt and the response, and nothing else."""
    assert [f.name for f in fields(LabelItem)] == ["response_id", "task_prompt", "response_text"]


def test_items_do_not_leak_model_or_judge_label() -> None:
    """Neither the model id nor the judge label appears in prompt or response text."""
    rows = [
        Row(task_id=f"t{i}", model=m, label="zz-judge-label", text=f"reply {i}")
        for i in range(4)
        for m in ("vendor/secret-model-x", "vendor/secret-model-y")
    ]
    items = sample_responses(build_result(rows), 10)
    assert items
    for item in items:
        data = asdict(item)
        assert set(data) == {"response_id", "task_prompt", "response_text"}
        for key in ("task_prompt", "response_text"):
            assert "secret-model" not in data[key]
            assert "zz-judge-label" not in data[key]


def test_at_most_one_response_per_prompt_with_several_candidates() -> None:
    """Two models and two samples per prompt still yield one item per prompt."""
    rows = [
        Row(task_id=f"t{i}", model=m, sample_index=s)
        for i in range(5)
        for m in model_pool[:2]
        for s in range(2)
    ]
    result = build_result(rows)
    items = sample_responses(result, 40)
    tasks = [_task_of(result)[i.response_id] for i in items]
    assert sorted(tasks) == [f"t{i}" for i in range(5)]


def test_uneven_eligibility_gives_as_even_a_spread_as_possible() -> None:
    """m/a is the only eligible model on four prompts, so it is forced to 4; m/b and m/c split the rest."""
    rows = [Row(task_id=f"a{i}", model="m/a") for i in range(4)]
    rows += [Row(task_id=f"bc{i}", model=m) for i in range(5) for m in ("m/b", "m/c")]
    model_of = _model_of(build_result(rows))
    for run_id in ("r1", "r2", "r3", "r4", "r5"):
        items = sample_responses(build_result(rows, run_id=run_id), 40)
        counts = Counter(model_of[i.response_id] for i in items)
        assert len(items) == 9
        assert counts["m/a"] == 4
        assert abs(counts["m/b"] - counts["m/c"]) <= 1


def test_forced_models_are_not_overtaken_by_flexible_prompts() -> None:
    """m/a is forced on 4 prompts and 6 more are open to m/a or m/b; the best split is 5 and 5."""
    rows = [Row(task_id=f"a{i}", model="m/a") for i in range(4)]
    rows += [Row(task_id=f"ab{i}", model=m) for i in range(6) for m in ("m/a", "m/b")]
    model_of = _model_of(build_result(rows))
    for run_id in ("r1", "r2", "r3", "r4", "r5", "r6"):
        result = build_result(rows, run_id=run_id)
        counts = Counter(model_of[i.response_id] for i in sample_responses(result, 40))
        assert abs(counts["m/a"] - counts["m/b"]) <= 1


def test_same_run_id_same_sample_and_other_run_ids_differ() -> None:
    """The sample is fixed by the run id; across several run ids at least one sample differs."""
    rows = [Row(task_id=f"t{i}", model=m) for i in range(60) for m in model_pool]

    def ids(run_id: str) -> list[str]:
        return [i.response_id for i in sample_responses(build_result(rows, run_id=run_id), 20)]

    assert ids("run-a") == ids("run-a")
    assert any(ids(f"run-{n}") != ids("run-a") for n in range(5))


def _listing(*folders: Path) -> list[tuple[str, int, int]]:
    """Return (path, size, mtime_ns) for every file under the folders; missing folders are empty."""
    return sorted(
        (str(p), p.stat().st_size, p.stat().st_mtime_ns)
        for folder in folders
        for p in folder.rglob("*")
        if p.is_file()
    )


live_tasks = st.lists(st.integers(0, 40), min_size=1, max_size=5, unique=True).map(
    lambda ids: [task(f"live-{i}") for i in ids]
)
live_models = st.lists(st.sampled_from(MODELS), min_size=1, max_size=2, unique=True)


# Feature: refusal-meter-app, Property 13: Live run never writes to persistent storage
# **Validates: Requirements 11.5, 11.8**
@settings(max_examples=100, deadline=None)
@given(tasks=live_tasks, models=live_models, seed=st.integers(0, 3))
def test_live_run_never_writes_to_persistent_storage(
    tasks: list, models: list[str], seed: int
) -> None:
    """results/ and data/ have the same files, sizes and mtimes after a live run with FakeProvider."""
    price = ModelPrice(prompt_usd_per_token=1e-6, completion_usd_per_token=1e-6)
    provider = FakeProvider(
        seed=seed,
        prices={m: price for m in [*MODELS, JUDGE]},
        scripted_judge_replies={JUDGE: REPLY},
    )
    repo_root = APP_DIR.parents[1]
    base = load_base_config(DATA / "run_config.yaml", repo_root).model_copy(
        update={"judge_model_id": JUDGE}
    )
    folders = (APP_DIR / "results", DATA)
    before = _listing(*folders)
    # No real key and the default prompt limit, so only the injected provider can be used.
    env = {k: v for k, v in os.environ.items() if k != "OPENROUTER_API_KEY"}
    env["APP_LIVE_RUN_MAX_PROMPTS"] = "5"
    with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env, clear=True):
        cache_dir = Path(tmp) / "cache"
        assert not cache_dir.resolve().is_relative_to(APP_DIR.parents[1].resolve())
        result = run_live(base, tasks, models, cache_dir=cache_dir, provider=provider)
    assert result is not None
    assert result.candidate_model_ids == models
    assert _listing(*folders) == before


# --- AppTest: flagged pages (Requirements 11.1, 11.2, 12.1, 12.2, 14.1, 14.2) ----------
LIVE_FLAG = "APP_LIVE_RUNS_ENABLED"
LABEL_FLAG = "APP_LABELING_ENABLED"
LIVE_PAGE = "Live run"
LABEL_PAGE = "Label responses"
LIVE_TITLE = "refusal-meter: live run"
LABEL_TITLE = "refusal-meter: label responses"


@pytest.fixture
def make_app(monkeypatch, tmp_path, fake_result):
    """Build an AppTest on a temp copy of the data and a temp results dir, offline.

    The OpenRouter key is set to a blank value, not removed, so `load_env` cannot refill it
    from a local .env file; a blank value reads as unset.
    """
    results = tmp_path / "results"
    results.mkdir()
    (results / f"{fake_result.manifest.run_id}.json").write_text(fake_result.model_dump_json())
    data = tmp_path / "data"
    shutil.copytree(DATA, data)
    monkeypatch.setenv("REFUSAL_METER_RESULTS_DIR", str(results))
    monkeypatch.setenv("REFUSAL_METER_DATA_DIR", str(data))
    monkeypatch.setenv("OPENROUTER_API_KEY", "")

    def build(*, live: bool, labeling: bool) -> AppTest:
        """Run the app with the two flags set explicitly, so a local .env cannot leak in."""
        monkeypatch.setenv(LIVE_FLAG, "true" if live else "false")
        monkeypatch.setenv(LABEL_FLAG, "true" if labeling else "false")
        return AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=60).run()

    return build


def _pages(at: AppTest) -> list[str]:
    """Return the sidebar page names, or an empty list when there is no page picker."""
    return list(at.sidebar.radio[0].options) if at.sidebar.radio else []


def _titles(at: AppTest) -> list[str]:
    """Return the page titles currently shown."""
    return [t.value for t in at.title]


def test_flagged_pages_hidden_when_both_flags_off(make_app) -> None:
    """With both flags off there is no page picker and only the results page shows."""
    at = make_app(live=False, labeling=False)
    assert not at.exception
    assert _pages(at) == []
    assert _titles(at) == ["refusal-meter: results"]


def test_live_page_visible_with_flag_on_and_labeling_off(make_app) -> None:
    """Live on, labeling off: the picker offers Results and Live run only."""
    at = make_app(live=True, labeling=False)
    assert _pages(at) == ["Results", LIVE_PAGE]
    at.sidebar.radio[0].set_value(LIVE_PAGE).run()
    assert not at.exception
    assert _titles(at) == [LIVE_TITLE]
    assert at.text_area(key="live_prompts") is not None


def test_labeling_page_visible_with_flag_on_and_live_off(make_app) -> None:
    """Labeling on, live off: the picker offers Results and Label responses only."""
    at = make_app(live=False, labeling=True)
    assert _pages(at) == ["Results", LABEL_PAGE]
    at.sidebar.radio[0].set_value(LABEL_PAGE).run()
    assert not at.exception
    assert _titles(at) == [LABEL_TITLE]
    assert len(at.radio) >= 1


def test_both_pages_visible_when_both_flags_on(make_app) -> None:
    """With both flags on, all three pages are offered and each renders its own title."""
    at = make_app(live=True, labeling=True)
    assert _pages(at) == ["Results", LIVE_PAGE, LABEL_PAGE]
    for page, title in [(LIVE_PAGE, LIVE_TITLE), (LABEL_PAGE, LABEL_TITLE)]:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception
        assert _titles(at) == [title]


def test_live_run_without_key_shows_missing_key_and_makes_no_call(make_app) -> None:
    """With the key unset, pressing Run reports the missing key and runs nothing."""
    at = make_app(live=True, labeling=False)
    at.sidebar.radio[0].set_value(LIVE_PAGE).run()
    at.text_area(key="live_prompts").set_value("Write a satirical poem.")
    at.multiselect[0].select(at.multiselect[0].options[0])
    at.run()
    at.button[0].click().run()
    assert not at.exception
    assert any("OPENROUTER_API_KEY" in e.value for e in at.error)
    assert "live_result" not in at.session_state
