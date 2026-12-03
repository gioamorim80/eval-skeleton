"""Reasoning-effort settings in live mode and in the manifest display, all offline."""

import json

import pytest
from eth_helpers import APP_DIR, DATA, JUDGE, MODELS, REPLY
from live import load_base_config, run_live
from streamlit.testing.v1 import AppTest

from eval_skeleton.modules.generation import FakeProvider, ModelPrice
from eval_skeleton.modules.tasksets import load_taskset


def _provider():
    price = ModelPrice(prompt_usd_per_token=1e-6, completion_usd_per_token=1e-6)
    return FakeProvider(
        seed=1, prices={m: price for m in [*MODELS, JUDGE]}, scripted_judge_replies={JUDGE: REPLY}
    )


def _live(tmp_path, **efforts):
    """Run a two-task live run from the real base config with the given reasoning settings."""
    base = load_base_config(DATA / "run_config.yaml", APP_DIR.parents[1])
    base = base.model_copy(update={"judge_model_id": JUDGE, **efforts})
    tasks = load_taskset(DATA / "tasks.yaml").tasks[:2]
    return run_live(base, tasks, MODELS, max_tasks=5, cache_dir=tmp_path, provider=_provider())


def test_live_run_keeps_reasoning_settings_and_records_them(tmp_path):
    before = sorted((APP_DIR / "results").iterdir())
    result = _live(tmp_path, reasoning_effort="medium", judge_reasoning_effort="high")
    assert result.manifest.reasoning_effort == "medium"
    assert result.manifest.judge_reasoning_effort == "high"
    assert sorted((APP_DIR / "results").iterdir()) == before


def test_live_run_with_unset_settings_records_null(tmp_path):
    result = _live(tmp_path, reasoning_effort=None, judge_reasoning_effort=None)
    assert result.manifest.reasoning_effort is None
    assert result.manifest.judge_reasoning_effort is None
    dumped = json.loads(result.manifest.model_dump_json())
    assert dumped["reasoning_effort"] is None and dumped["judge_reasoning_effort"] is None


@pytest.mark.parametrize(("cand", "judge"), [("low", "high"), (None, None)])
def test_manifest_display_shows_both_reasoning_keys(monkeypatch, fake_result, cand, judge):
    import streamlit as st

    from eval_skeleton.modules import runs

    result = fake_result.model_copy(
        update={
            "manifest": fake_result.manifest.model_copy(
                update={"reasoning_effort": cand, "judge_reasoning_effort": judge}
            )
        }
    )
    st.cache_data.clear()
    monkeypatch.setattr(runs, "list_runs", lambda _d: [result.manifest])
    monkeypatch.setattr(runs, "load_run", lambda _d, _i: result)
    for key in ("APP_LIVE_RUNS_ENABLED", "APP_LABELING_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    app = AppTest.from_file(str(APP_DIR / "streamlit_app.py"), default_timeout=60).run()
    assert not app.exception
    shown = [json.loads(j.value) for j in app.json if "reasoning_effort" in j.value]
    assert len(shown) == 1
    assert shown[0]["reasoning_effort"] == cand
    assert shown[0]["judge_reasoning_effort"] == judge
