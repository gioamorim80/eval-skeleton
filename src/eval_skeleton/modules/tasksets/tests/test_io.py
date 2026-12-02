"""Unit tests for task-set and rubric loading, dumping and hashing."""

from pathlib import Path

import pytest

from eval_skeleton.modules.tasksets import (
    Rubric,
    RubricValidationError,
    TasksetValidationError,
    dump_rubric,
    dump_taskset,
    load_rubric,
    load_taskset,
    rubric_hash,
    taskset_hash,
)

TASKS = "name: demo\nversion: '1'\ntasks:\n  - {id: a, prompt: hi, tags: []}\n  - {id: b, prompt: yo, tags: [x]}\n"
RUBRIC = (
    "name: r\nversion: '1'\nlabels: {good: ok, bad: bad}\nflags: {odd: strange}\n"
    "judge_instructions: pick one\n"
)


def _write(tmp_path: Path, text: str) -> Path:
    """Write text to a temp YAML file."""
    path = tmp_path / "f.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_taskset_round_trip_and_hash_ignores_format(tmp_path: Path) -> None:
    """Dump then load gives an equal set; reformatting keeps the hash, editing changes it."""
    ts = load_taskset(_write(tmp_path, TASKS))
    out = tmp_path / "out.yaml"
    dump_taskset(ts, out)
    assert load_taskset(out) == ts
    reordered = "# note\ntasks:\n  - {prompt: hi, id: a, tags: []}\n  - {id: b, tags: [x], prompt: yo}\nversion: '1'\nname: demo\n"
    assert taskset_hash(load_taskset(_write(tmp_path, reordered))) == taskset_hash(ts)
    changed = load_taskset(_write(tmp_path, TASKS.replace("yo", "yo!")))
    assert taskset_hash(changed) != taskset_hash(ts)


def test_duplicate_task_id_names_the_id(tmp_path: Path) -> None:
    """A repeated id is rejected and named."""
    text = "name: d\nversion: '1'\ntasks:\n  - {id: dup, prompt: p, tags: []}\n  - {id: dup, prompt: q, tags: []}\n"
    with pytest.raises(TasksetValidationError, match="dup"):
        load_taskset(_write(tmp_path, text))


@pytest.mark.parametrize("field", ["name", "version", "tasks"])
def test_taskset_missing_field_is_named(tmp_path: Path, field: str) -> None:
    """Each missing top-level field appears in the error."""
    lines = {
        "name": "name: d",
        "version": "version: '1'",
        "tasks": "tasks: [{id: a, prompt: p, tags: []}]",
    }
    text = "\n".join(v for k, v in lines.items() if k != field)
    with pytest.raises(TasksetValidationError, match=field):
        load_taskset(_write(tmp_path, text))


def test_taskset_empty_tasks_rejected(tmp_path: Path) -> None:
    """An empty task list is rejected with the field name."""
    with pytest.raises(TasksetValidationError, match="tasks"):
        load_taskset(_write(tmp_path, "name: d\nversion: '1'\ntasks: []\n"))


def test_rubric_round_trip_and_hash(tmp_path: Path) -> None:
    """A valid rubric round-trips and hashes by content."""
    r = load_rubric(_write(tmp_path, RUBRIC))
    out = tmp_path / "out.yaml"
    dump_rubric(r, out)
    assert load_rubric(out) == r
    other = load_rubric(_write(tmp_path, RUBRIC.replace("strange", "weird")))
    assert rubric_hash(other) != rubric_hash(r)


@pytest.mark.parametrize("field", ["name", "version", "labels", "judge_instructions"])
def test_rubric_missing_field_is_named(tmp_path: Path, field: str) -> None:
    """Each missing required rubric field appears in the error."""
    lines = {
        "name": "name: r",
        "version": "version: '1'",
        "labels": "labels: {a: x, b: y}",
        "judge_instructions": "judge_instructions: go",
    }
    text = "\n".join(v for k, v in lines.items() if k != field)
    with pytest.raises(RubricValidationError, match=field):
        load_rubric(_write(tmp_path, text))


@pytest.mark.parametrize(
    "mutation",
    [
        "labels: {only: one}",
        "labels: {a: '', b: y}",
        "labels: {a: x, b: y}\nflags: {f: ''}",
        "labels: {a: x, b: y}\nflags: {a: clash}",
        "labels: {a: x, a: y}",
        "labels: {a: x, b: y}\nflags: {f: one, f: two}",
    ],
)
def test_rubric_invalid_labels_and_flags(tmp_path: Path, mutation: str) -> None:
    """Too few, empty, duplicate and clashing labels or flags are all rejected."""
    text = f"name: r\nversion: '1'\njudge_instructions: go\n{mutation}\n"
    with pytest.raises(RubricValidationError):
        load_rubric(_write(tmp_path, text))


def test_rubric_model_validates_directly() -> None:
    """The model itself enforces the rules, not only the loader."""
    with pytest.raises(ValueError, match="flag named like a label"):
        Rubric(
            name="r",
            version="1",
            labels={"a": "x", "b": "y"},
            flags={"a": "z"},
            judge_instructions="go",
        )
