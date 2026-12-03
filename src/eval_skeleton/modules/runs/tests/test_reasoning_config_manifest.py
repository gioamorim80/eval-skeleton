"""Tests for reasoning-effort config validation and manifest loading (spec tasks 3.4)."""

import json
from pathlib import Path

import pytest

from eval_skeleton.modules.runs import RunConfig, RunManifest, load_run
from eval_skeleton.modules.runs.core.models import (
    RunConfigError,
    RunResult,
    RunStatus,
    parse_run_config,
)

_FIELDS = ("reasoning_effort", "judge_reasoning_effort")


def _base(**over: object) -> dict:
    """A valid openrouter config mapping with overrides applied."""
    data: dict = {
        "taskset_path": "t.yaml",
        "rubric_path": "r.yaml",
        "candidate_model_ids": ["a/m1"],
        "conditions": [{"name": "plain"}],
        "judge_model_id": "j/judge",
        "max_cost_usd": 1.0,
        "output_dir": "out",
    }
    data.update(over)
    return data


def _manifest_dict() -> dict:
    """A manifest mapping as written before the reasoning fields existed."""
    manifest = RunManifest(
        run_id="old-run",
        created_at_utc="2025-01-01T00:00:00Z",
        git_commit="abc123",
        status=RunStatus.COMPLETED,
        cost_cap_usd=1.0,
    )
    data = json.loads(manifest.model_dump_json())
    for field in _FIELDS:
        del data[field]
    return data


@pytest.mark.parametrize("field", _FIELDS)
def test_unknown_value_rejected_naming_field_via_parse(field: str) -> None:
    """parse_run_config raises RunConfigError that names the offending field."""
    with pytest.raises(RunConfigError, match=field):
        parse_run_config(_base(**{field: "extreme"}))


@pytest.mark.parametrize("field", _FIELDS)
def test_unknown_value_rejected_naming_field_direct(field: str) -> None:
    """Direct construction raises a pydantic error that names the field."""
    with pytest.raises(ValueError, match=field):
        RunConfig(**_base(**{field: "extreme"}))


@pytest.mark.parametrize("value", ["none", "minimal", "low", "medium", "high"])
def test_valid_values_accepted_per_role(value: str) -> None:
    """Each allowed value loads, and the two fields are independent."""
    cfg = parse_run_config(_base(reasoning_effort=value))
    assert cfg.reasoning_effort == value
    assert cfg.judge_reasoning_effort is None
    cfg = parse_run_config(_base(judge_reasoning_effort=value))
    assert cfg.reasoning_effort is None
    assert cfg.judge_reasoning_effort == value


def test_omitted_fields_default_to_none() -> None:
    """A config without the keys loads with both unset."""
    cfg = parse_run_config(_base())
    assert (cfg.reasoning_effort, cfg.judge_reasoning_effort) == (None, None)


def test_unset_manifest_dumps_null_keys() -> None:
    """Unset values serialize as null rather than being omitted."""
    data = json.loads(RunManifest.model_validate({**_manifest_dict()}).model_dump_json())
    for field in _FIELDS:
        assert field in data
        assert data[field] is None


def test_old_manifest_json_loads_with_both_none() -> None:
    """A manifest JSON with neither key loads through model_validate_json."""
    manifest = RunManifest.model_validate_json(json.dumps(_manifest_dict()))
    assert (manifest.reasoning_effort, manifest.judge_reasoning_effort) == (None, None)


def test_old_saved_run_loads_via_load_run(tmp_path: Path) -> None:
    """A saved run file whose manifest lacks the keys loads with both None."""
    result = {"manifest": _manifest_dict(), "responses": [], "judgements": []}
    assert not any(f in result["manifest"] for f in _FIELDS)
    (tmp_path / "old-run.json").write_text(json.dumps(result), encoding="utf-8")

    loaded = load_run(tmp_path, "old-run")

    assert isinstance(loaded, RunResult)
    assert loaded.manifest.reasoning_effort is None
    assert loaded.manifest.judge_reasoning_effort is None


def test_saved_run_with_values_keeps_them(tmp_path: Path) -> None:
    """Mirror case: a manifest that has the keys keeps their values on load."""
    manifest = {**_manifest_dict(), "reasoning_effort": "low", "judge_reasoning_effort": "high"}
    result = {"manifest": manifest, "responses": [], "judgements": []}
    (tmp_path / "new-run.json").write_text(json.dumps(result), encoding="utf-8")

    loaded = load_run(tmp_path, "new-run")

    assert loaded.manifest.reasoning_effort == "low"
    assert loaded.manifest.judge_reasoning_effort == "high"
