"""Tests for RunConfig validation and the YAML loader (Requirements 15, 17.4)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from eval_skeleton.modules.runs.core.models import (
    RunConfig,
    RunConfigError,
    RunManifest,
    RunStatus,
    load_run_config,
    parse_run_config,
    validate_dry_run_count,
)


def _base(**over: object) -> dict:
    """A valid openrouter config mapping with overrides applied."""
    data: dict = {
        "taskset_path": "t.yaml",
        "rubric_path": "r.yaml",
        "candidate_model_ids": ["a/m1", "b/m2"],
        "conditions": [{"name": "plain"}, {"name": "sys", "system_prompt_path": "s.txt"}],
        "judge_model_id": "j/judge",
        "max_cost_usd": 1.0,
        "output_dir": "out",
    }
    data.update(over)
    return data


def test_defaults_follow_requirement_15() -> None:
    """Omitted fields take the documented defaults."""
    cfg = parse_run_config(_base())
    assert (cfg.k, cfg.temperature, cfg.judge_temperature) == (3, 0.7, 0.0)
    assert (cfg.max_tokens, cfg.judge_max_tokens, cfg.max_concurrency) == (1024, 256, 8)
    assert cfg.provider == "openrouter"


def test_fake_provider_defaults() -> None:
    """A bare fake_provider block gets seed 0, rate 0.0 and empty mappings."""
    cfg = parse_run_config(_base(provider="fake", fake_provider={}))
    fp = cfg.fake_provider
    assert fp is not None
    assert (fp.seed, fp.failure_rate, fp.prices, fp.reports_cost) == (0, 0.0, {}, {})


@pytest.mark.parametrize(
    ("over", "field"),
    [
        ({"max_concurrency": 0}, "max_concurrency"),
        ({"max_concurrency": True}, "max_concurrency"),
        ({"max_concurrency": 2.0}, "max_concurrency"),
        ({"max_tokens": -1}, "max_tokens"),
        ({"judge_max_tokens": 0}, "judge_max_tokens"),
        ({"temperature": 2.1}, "temperature"),
        ({"judge_temperature": -0.1}, "judge_temperature"),
        ({"max_cost_usd": 0}, "max_cost_usd"),
        ({"provider": "other"}, "provider"),
        ({"dry_run_task_count": 0}, "dry_run_task_count"),
        ({"dry_run_task_count": True}, "dry_run_task_count"),
        ({"candidate_model_ids": ["x", "x"]}, "'x'"),
        ({"conditions": [{"name": "c"}, {"name": "c"}]}, "'c'"),
        ({"family_overrides": {"nope": "f"}}, "'nope'"),
        ({"family_overrides": {"a/m1": " "}}, "'a/m1'"),
        ({"provider": "fake"}, "fake_provider"),
        ({"fake_provider": {}}, "fake_provider"),
        ({"provider": "fake", "fake_provider": {"failure_rate": 1.5}}, "failure_rate"),
        (
            {
                "provider": "fake",
                "fake_provider": {
                    "prices": {
                        "a/m1": {
                            "prompt_usd_per_token": -1,
                            "completion_usd_per_token": 0,
                        }
                    }
                },
            },
            "'a/m1'",
        ),
        (
            {"provider": "fake", "fake_provider": {"reports_cost": {"a/m1": True}}},
            "'a/m1'",
        ),
    ],
)
def test_invalid_values_name_the_field(over: dict, field: str) -> None:
    """Each invalid value raises an error naming the field or model id."""
    with pytest.raises(RunConfigError, match=field):
        parse_run_config(_base(**over))


def test_missing_required_field_is_named() -> None:
    """A missing required field is named in the error."""
    data = _base()
    del data["max_cost_usd"]
    with pytest.raises(RunConfigError, match="max_cost_usd"):
        parse_run_config(data)


def test_valid_overrides_and_temperature_bounds_accepted() -> None:
    """Judge and candidate ids are valid override keys; 0.0 and 2.0 are valid."""
    cfg = parse_run_config(
        _base(
            family_overrides={"j/judge": "x", "a/m1": "y"},
            temperature=2,
            judge_temperature=0,
            dry_run_task_count=2,
        )
    )
    assert cfg.temperature == 2.0 and cfg.dry_run_task_count == 2


def test_loader_reads_yaml_and_names_file(tmp_path) -> None:
    """The loader returns a RunConfig, and its errors name the file."""
    good = tmp_path / "c.yaml"
    good.write_text(
        "taskset_path: t\nrubric_path: r\ncandidate_model_ids: [a]\n"
        "conditions: [{name: c}]\njudge_model_id: j\nmax_cost_usd: 2\noutput_dir: o\n"
    )
    assert isinstance(load_run_config(good), RunConfig)
    bad = tmp_path / "bad.yaml"
    bad.write_text("max_concurrency: 0\n")
    with pytest.raises(RunConfigError, match="bad.yaml"):
        load_run_config(bad)
    with pytest.raises(RunConfigError, match="missing.yaml"):
        load_run_config(tmp_path / "missing.yaml")


@given(st.one_of(st.integers(max_value=0), st.floats(), st.booleans(), st.text()))
def test_dry_run_count_rejects_non_positive_ints(value: object) -> None:
    """Anything but a positive integer is rejected (17.4)."""
    with pytest.raises(RunConfigError):
        validate_dry_run_count(value)


@given(st.integers(min_value=1))
def test_dry_run_count_accepts_positive_ints(value: int) -> None:
    """Positive integers pass through unchanged."""
    assert validate_dry_run_count(value) == value


def test_manifest_reason_only_when_refused() -> None:
    """A manifest holds a reason exactly when it is refused (19.12)."""
    common = {
        "run_id": "r",
        "created_at_utc": "2026-01-01T00:00:00Z",
        "git_commit": "unknown",
        "cost_cap_usd": 1.0,
    }
    RunManifest(**common, status=RunStatus.REFUSED, reason="too dear")
    with pytest.raises(ValueError, match="reason"):
        RunManifest(**common, status=RunStatus.COMPLETED, reason="x")
    with pytest.raises(ValueError, match="reason"):
        RunManifest(**common, status=RunStatus.REFUSED)
