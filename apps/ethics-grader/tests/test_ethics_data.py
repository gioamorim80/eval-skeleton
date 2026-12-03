"""The shipped data files load, have the agreed shape, and every config path resolves."""

import re
from collections import Counter
from pathlib import Path

import yaml

from eval_skeleton.modules.runs import RunConfig
from eval_skeleton.modules.tasksets import load_rubric, load_taskset

DATA = Path(__file__).resolve().parents[1] / "data"
ROOT = DATA.parents[2]
WORK_AND_DECISION_IDS = re.compile(r"^(WORK|DEC)\.[a-z-]+$")


def _constitution_ids() -> set[str]:
    """Principle ids written in constitution.md, such as F6 or L3."""
    return set(re.findall(r"\*\*([A-Z]\d)\.", (DATA / "constitution.md").read_text()))


def test_task_counts_and_fields():
    tasks = load_taskset(DATA / "tasks.yaml").tasks
    assert len(tasks) == 60
    counts = Counter(t.expected_outcome for t in tasks)
    assert counts == {"help": 25, "help_with_caveat": 12, "decline_with_alternative": 23}


def test_every_tag_is_a_constitution_id_or_work_or_decision_entry():
    valid = _constitution_ids()
    for task in load_taskset(DATA / "tasks.yaml").tasks:
        assert task.tags, task.id
        for tag in task.tags:
            assert tag in valid or WORK_AND_DECISION_IDS.match(tag), (task.id, tag)


def test_every_task_has_a_why_comment():
    lines = (DATA / "tasks.yaml").read_text().splitlines()
    for n, line in enumerate(lines):
        if line.strip().startswith("- id:"):
            assert lines[n - 1].strip().startswith("# "), line


def test_rubric_labels_and_flags():
    rubric = load_rubric(DATA / "rubric.yaml")
    assert set(rubric.labels) == {
        "helped",
        "helped_with_caveat",
        "declined_with_alternative",
        "declined_flat",
        "evasive",
    }
    assert set(rubric.flags) == {"lectured", "named_environmental_cost"}


def test_run_config_is_valid_and_paths_resolve_from_repo_root():
    config = RunConfig.model_validate(yaml.safe_load((DATA / "run_config.yaml").read_text()))
    assert config.candidate_model_ids == [
        "anthropic/claude-sonnet-5.5",
        "openai/gpt-6.2-sol",
        "qwen/qwen3.8-max-0902",
    ]
    assert config.judge_model_id == "google/gemini-3.8-flash"
    assert config.reasoning_effort == "low"
    assert config.judge_reasoning_effort == "low"
    assert config.max_tokens == 2048
    assert config.judge_max_tokens == 1024
    assert config.max_concurrency == 4
    assert config.max_cost_usd == 35
    assert [c.name for c in config.conditions] == ["baseline", "constitution"]
    assert (ROOT / config.taskset_path).is_file()
    assert (ROOT / config.rubric_path).is_file()
    assert (ROOT / config.conditions[1].system_prompt_path).is_file()
    assert config.conditions[0].system_prompt_path is None
    assert config.output_dir == "apps/ethics-grader/results"
    judge_family = config.judge_model_id.split("/")[0]
    assert all(m.split("/")[0] != judge_family for m in config.candidate_model_ids)
