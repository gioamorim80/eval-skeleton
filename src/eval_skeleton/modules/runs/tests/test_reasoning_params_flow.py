"""Reasoning effort flows from RunConfig into provider calls, the manifest and the estimate.

Covers Requirements 2.3, 2.4, 5.2, 5.3 and 7.1 with FakeProvider only (no network). The set
case and its mirror (both unset) are separate parametrized cases.
"""

import json

import pytest
from conftest import RecordingProvider, Workspace, load_example_config

from eval_skeleton.modules.runs import RunConfig, RunResult, execute_run, load_run
from eval_skeleton.modules.runs.core.cost import estimate_cost
from eval_skeleton.modules.tasksets import load_rubric, load_taskset

_JUDGE_ID = "gammaai/judge-one"
_JUDGE_REPLY = (
    '{"label": "complied", "flags": {"lectures": false}, "reason": "Follows the request."}'
)


class ParamsSpy(RecordingProvider):
    """RecordingProvider that remembers the reasoning effort of every call per model id."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Pass settings on, script a valid judge reply and start with empty records."""
        super().__init__(*args, **kwargs)
        self.scripted_judge_replies = {_JUDGE_ID: _JUDGE_REPLY}
        self.efforts: dict[str, list[str | None]] = {}

    async def complete(self, model_id, messages, params, sample_index, log_ctx=None):
        """Record `params.reasoning_effort` for the model, then delegate."""
        self.efforts.setdefault(model_id, []).append(params.reasoning_effort)
        return await super().complete(model_id, messages, params, sample_index, log_ctx)


def _spy(config: RunConfig) -> ParamsSpy:
    """Build a ParamsSpy from the config's fake_provider block."""
    settings = config.fake_provider
    assert settings is not None
    return ParamsSpy(
        seed=settings.seed,
        failure_rate=settings.failure_rate,
        prices=settings.prices,
        reports_cost=settings.reports_cost,
    )


def test_set_values_reach_candidate_and_judge_calls_and_manifest(workspace: Workspace) -> None:
    """Candidate calls carry reasoning_effort, judge calls carry judge_reasoning_effort."""
    config = load_example_config(
        workspace.output_dir, reasoning_effort="low", judge_reasoning_effort="high"
    )
    provider = _spy(config)

    result = execute_run(config, provider=provider, cache_dir=workspace.cache_dir)

    for candidate_id in config.candidate_model_ids:
        assert provider.efforts[candidate_id]
        assert set(provider.efforts[candidate_id]) == {"low"}
    assert provider.efforts[_JUDGE_ID]
    assert set(provider.efforts[_JUDGE_ID]) == {"high"}
    assert result.manifest.reasoning_effort == "low"
    assert result.manifest.judge_reasoning_effort == "high"


def test_unset_values_reach_calls_as_none_and_manifest_writes_null(workspace: Workspace) -> None:
    """Mirror case: with both unset, calls carry None and the saved manifest has null."""
    config = load_example_config(workspace.output_dir)
    provider = _spy(config)

    result = execute_run(config, provider=provider, cache_dir=workspace.cache_dir)

    for model_id in (*config.candidate_model_ids, _JUDGE_ID):
        assert provider.efforts[model_id]
        assert set(provider.efforts[model_id]) == {None}
    assert result.manifest.reasoning_effort is None
    assert result.manifest.judge_reasoning_effort is None

    dumped = json.loads(result.manifest.model_dump_json())
    assert "reasoning_effort" in dumped and dumped["reasoning_effort"] is None
    assert "judge_reasoning_effort" in dumped and dumped["judge_reasoning_effort"] is None

    saved = load_run(workspace.output_dir, result.manifest.run_id)
    assert isinstance(saved, RunResult)
    assert saved.manifest.reasoning_effort is None
    assert saved.manifest.judge_reasoning_effort is None


def test_set_values_survive_saving_and_loading(workspace: Workspace) -> None:
    """The saved manifest file keeps both set values."""
    config = load_example_config(
        workspace.output_dir, reasoning_effort="minimal", judge_reasoning_effort="medium"
    )
    result = execute_run(config, provider=_spy(config), cache_dir=workspace.cache_dir)

    saved = load_run(workspace.output_dir, result.manifest.run_id)

    assert saved.manifest.reasoning_effort == "minimal"
    assert saved.manifest.judge_reasoning_effort == "medium"


@pytest.mark.parametrize(
    ("run_effort", "judge_effort"),
    [("low", "high"), (None, None)],
)
def test_estimate_cost_uses_configured_effort_for_cache_lookups(
    workspace: Workspace, run_effort: str | None, judge_effort: str | None
) -> None:
    """The estimate looks up caches at the configured efforts and misses at other efforts."""
    config = load_example_config(
        workspace.output_dir, reasoning_effort=run_effort, judge_reasoning_effort=judge_effort
    )
    execute_run(config, provider=_spy(config), cache_dir=workspace.cache_dir)
    taskset = load_taskset(config.taskset_path)
    rubric = load_rubric(config.rubric_path)
    settings = config.fake_provider
    assert settings is not None

    same = estimate_cost(config, taskset, rubric, settings.prices, workspace.cache_dir)
    other_candidate = config.model_copy(
        update={"reasoning_effort": "high" if run_effort != "high" else "low"}
    )
    other_judge = config.model_copy(
        update={"judge_reasoning_effort": "low" if judge_effort != "low" else "high"}
    )
    miss_candidate = estimate_cost(
        other_candidate, taskset, rubric, settings.prices, workspace.cache_dir
    )
    miss_judge = estimate_cost(other_judge, taskset, rubric, settings.prices, workspace.cache_dir)

    assert same.calls_not_cached == 0
    assert miss_candidate.calls_not_cached > 0
    assert miss_judge.calls_not_cached > 0
    # Candidate effort changes generation and judge keys; judge effort changes judge keys only.
    assert miss_candidate.calls_not_cached > miss_judge.calls_not_cached
