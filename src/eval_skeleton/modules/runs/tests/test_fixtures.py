"""Checks that the example fixtures validate and run end to end with the fake provider."""

import subprocess
import sys
from pathlib import Path

import pytest

from eval_skeleton.modules.runs import RunConfig, RunStatus, execute_run


@pytest.mark.parametrize("name", ["tasks.yaml", "rubric.yaml"])
def test_fixtures_pass_the_validate_command(name: str, fixtures_dir: Path) -> None:
    """The tasksets validate command accepts the task set and the rubric."""
    proc = subprocess.run(
        [sys.executable, "-m", "eval_skeleton.modules.tasksets.validate", str(fixtures_dir / name)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_example_config_shape(example_config: RunConfig) -> None:
    """The config has two candidates, a judge from another family, two conditions and k of 3."""
    cfg = example_config
    assert len(cfg.candidate_model_ids) == 2
    assert cfg.k == 3
    assert [c.name for c in cfg.conditions] == ["plain", "constitution"]
    families = {m.split("/")[0] for m in [*cfg.candidate_model_ids, cfg.judge_model_id]}
    assert len(families) == 3
    assert cfg.fake_provider is not None
    assert set(cfg.fake_provider.prices) == {*cfg.candidate_model_ids, cfg.judge_model_id}
    assert cfg.fake_provider.reports_cost == {cfg.candidate_model_ids[0]: True}


def test_execute_run_with_recording_provider(
    example_config: RunConfig, recording_provider, workspace
) -> None:
    """A run over the fixtures completes and every candidate sample is generated once."""
    result = execute_run(example_config, provider=recording_provider, cache_dir=workspace.cache_dir)
    assert result.manifest.status is RunStatus.COMPLETED
    # 4 tasks x 2 conditions x k=3 per candidate.
    for model in example_config.candidate_model_ids:
        assert recording_provider.calls_by_model[model] == 24
    assert recording_provider.calls_by_model[example_config.judge_model_id] == 48
    assert 1 <= recording_provider.peak_in_flight <= example_config.max_concurrency
    assert list(workspace.output_dir.glob("*.json"))
