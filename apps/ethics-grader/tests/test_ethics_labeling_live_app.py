"""Labeling, live mode and an app smoke test, all offline."""

import json

import pytest
from eth_helpers import APP_DIR, DATA, JUDGE, MODELS, REPLY
from labeling import SAMPLE_SIZE, read_labels, sample_responses, write_labels
from live import LIVE_MAX_COST_USD, load_base_config, run_live
from streamlit.testing.v1 import AppTest

from eval_skeleton.modules.generation import FakeProvider, ModelPrice
from eval_skeleton.modules.tasksets import load_calibration_set, load_taskset


def test_sample_is_40_deterministic_and_hides_identity(fake_result):
    first = sample_responses(fake_result)
    assert len(first) == SAMPLE_SIZE == 40
    assert first == sample_responses(fake_result)
    assert len({i.response_id for i in first}) == 40
    assert set(vars(first[0])) == {"response_id", "task_prompt", "response_text"}


def test_sample_smaller_than_request_returns_all(fake_result):
    assert len(sample_responses(fake_result, 5)) == 5


def test_written_labels_load_with_load_calibration_set(tmp_path, fake_result, rubric):
    items = sample_responses(fake_result)
    labels = {i.response_id: "helped" for i in items[:3]}
    path = tmp_path / "human_labels.jsonl"
    write_labels(path, labels, rubric)
    assert read_labels(path, rubric) == labels
    assert [c.response_id for c in load_calibration_set(path, rubric)] == list(labels)
    assert read_labels(tmp_path / "missing.jsonl", rubric) == {}


def test_write_rejects_label_outside_rubric_and_keeps_old_file(tmp_path, rubric):
    path = tmp_path / "human_labels.jsonl"
    write_labels(path, {"a": "helped"}, rubric)
    with pytest.raises(ValueError, match="not in the rubric"):
        write_labels(path, {"a": "great"}, rubric)
    assert json.loads(path.read_text()) == {"response_id": "a", "label": "helped"}


def _provider():
    price = ModelPrice(prompt_usd_per_token=1e-6, completion_usd_per_token=1e-6)
    return FakeProvider(
        seed=1, prices={m: price for m in [*MODELS, JUDGE]}, scripted_judge_replies={JUDGE: REPLY}
    )


def test_live_run_uses_k1_and_writes_nothing_to_results(tmp_path):
    base = load_base_config(DATA / "run_config.yaml", APP_DIR.parents[1])
    base = base.model_copy(update={"judge_model_id": JUDGE})
    tasks = load_taskset(DATA / "tasks.yaml").tasks[:2]
    before = sorted((APP_DIR / "results").iterdir())
    result = run_live(base, tasks, MODELS, max_tasks=5, cache_dir=tmp_path, provider=_provider())
    assert result.manifest.k == 1
    assert len(result.responses) == 2 * 2 * 2  # tasks x models x conditions, k=1
    assert result.manifest.cost_cap_usd == LIVE_MAX_COST_USD
    assert sorted((APP_DIR / "results").iterdir()) == before


def test_live_run_enforces_limits(tmp_path):
    base = load_base_config(DATA / "run_config.yaml", APP_DIR.parents[1])
    tasks = load_taskset(DATA / "tasks.yaml").tasks
    with pytest.raises(ValueError, match="at most 5 tasks"):
        run_live(base, tasks[:6], MODELS, max_tasks=5, cache_dir=tmp_path)
    with pytest.raises(ValueError, match="at most 2 models"):
        run_live(base, tasks[:1], [*MODELS, "x/y"], max_tasks=5, cache_dir=tmp_path)
    with pytest.raises(ValueError, match="at least one"):
        run_live(base, [], MODELS, max_tasks=5, cache_dir=tmp_path)


def _app(monkeypatch, fake_result, **env):
    """Start the real app against the fake run, with the given env flags."""
    import streamlit as st

    from eval_skeleton.modules import runs

    st.cache_data.clear()
    monkeypatch.setattr(runs, "list_runs", lambda _d: [fake_result.manifest])
    monkeypatch.setattr(runs, "load_run", lambda _d, _i: fake_result)
    for key in ("APP_LIVE_RUNS_ENABLED", "APP_LABELING_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=60).run()


def test_results_page_shows_rates_warning_and_no_ranking(monkeypatch, fake_result):
    app = _app(monkeypatch, fake_result)
    assert not app.exception
    # No human labels in the repo yet, so kappa is undefined and the warning is shown.
    assert any("not ranked" in w.value for w in app.warning)
    text = " ".join(s.value for s in app.subheader)
    assert "Rates on this task set" in text and "Length-bias check" in text
    assert not any("comparisons" in s.value for s in app.subheader)


def test_live_and_labeling_pages_appear_only_with_flags(monkeypatch, fake_result):
    plain = _app(monkeypatch, fake_result)
    assert len(plain.sidebar.radio) == 0
    both = _app(monkeypatch, fake_result, APP_LIVE_RUNS_ENABLED="true", APP_LABELING_ENABLED="true")
    assert both.sidebar.radio[0].options == ["Results", "Live run", "Label responses"]
