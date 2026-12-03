"""Shared fixtures: a small offline run made with FakeProvider, never the network."""

import pytest
import yaml
from eth_helpers import APP_DIR, DATA, JUDGE, MODELS, REPLY

from eval_skeleton.modules.generation import FakeProvider, ModelPrice
from eval_skeleton.modules.runs import RunConfig, RunResult, execute_run
from eval_skeleton.modules.tasksets import load_rubric


@pytest.fixture(scope="session")
def rubric():
    """The app's real rubric."""
    return load_rubric(DATA / "rubric.yaml")


@pytest.fixture(scope="session")
def fake_result(tmp_path_factory) -> RunResult:
    """A finished run over the real task set: two fake models, both conditions, k=2."""
    price = ModelPrice(prompt_usd_per_token=1e-6, completion_usd_per_token=1e-6)
    provider = FakeProvider(
        seed=1,
        prices={m: price for m in [*MODELS, JUDGE]},
        scripted_judge_replies={JUDGE: REPLY},
    )
    data = yaml.safe_load((DATA / "run_config.yaml").read_text())
    root = APP_DIR.parents[1]
    out = tmp_path_factory.mktemp("run")
    data.update(
        taskset_path=str(root / data["taskset_path"]),
        rubric_path=str(root / data["rubric_path"]),
        candidate_model_ids=MODELS,
        judge_model_id=JUDGE,
        k=2,
        output_dir=str(out),
        max_cost_usd=100,
    )
    for c in data["conditions"]:
        if "system_prompt_path" in c:
            c["system_prompt_path"] = str(root / c["system_prompt_path"])
    return execute_run(RunConfig.model_validate(data), provider=provider, cache_dir=out / "cache")
