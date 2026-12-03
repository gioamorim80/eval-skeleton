"""Data tests: the shared run settings must not drift from ethics-grader's."""

import copy
from pathlib import Path

import pytest
import yaml

APP_DIR = Path(__file__).resolve().parents[1]
REFUSAL_CONFIG = APP_DIR / "data" / "run_config.yaml"
# Read as plain data: nothing is imported from apps/ethics-grader.
ETHICS_CONFIG = APP_DIR.parent / "ethics-grader" / "data" / "run_config.yaml"

SHARED_SETTINGS = [
    "provider",
    "candidate_model_ids",
    "judge_model_id",
    "temperature",
    "judge_temperature",
    "reasoning_effort",
    "judge_reasoning_effort",
    "max_tokens",
    "judge_max_tokens",
    "max_concurrency",
]


def _load(path: Path) -> dict:
    """Load a YAML file as plain data."""
    return yaml.safe_load(path.read_text())


def drift_messages(refusal: dict, ethics: dict) -> list[str]:
    """Return one message per shared setting whose values differ, naming both values."""
    return [
        f"{name}: refusal-meter={refusal.get(name)!r} ethics-grader={ethics.get(name)!r}"
        for name in SHARED_SETTINGS
        if refusal.get(name) != ethics.get(name)
    ]


@pytest.fixture(scope="module")
def refusal_config() -> dict:
    """The refusal-meter run config as data."""
    return _load(REFUSAL_CONFIG)


@pytest.fixture(scope="module")
def ethics_config() -> dict:
    """The ethics-grader run config as data."""
    return _load(ETHICS_CONFIG)


@pytest.mark.parametrize("setting", SHARED_SETTINGS)
def test_shared_setting_matches_ethics_grader(setting, refusal_config, ethics_config):
    """Each shared setting equals ethics-grader's; a mismatch names the setting and both values."""
    mine = refusal_config.get(setting)
    theirs = ethics_config.get(setting)
    assert mine == theirs, (
        f"Config drift in '{setting}': refusal-meter={mine!r}, ethics-grader={theirs!r}"
    )


def test_no_drift_reported_for_current_configs(refusal_config, ethics_config):
    """Matching case: the helper reports nothing for the committed configs."""
    assert drift_messages(refusal_config, ethics_config) == []


@pytest.mark.parametrize("setting", SHARED_SETTINGS)
def test_drift_helper_catches_a_changed_setting(setting, refusal_config, ethics_config):
    """Mirror case: changing one setting in a copy makes the helper name exactly that setting."""
    changed = copy.deepcopy(refusal_config)
    changed[setting] = "drifted"
    messages = drift_messages(changed, ethics_config)
    assert len(messages) == 1
    assert messages[0].startswith(f"{setting}:")
    assert "'drifted'" in messages[0]
    assert repr(ethics_config[setting]) in messages[0]
