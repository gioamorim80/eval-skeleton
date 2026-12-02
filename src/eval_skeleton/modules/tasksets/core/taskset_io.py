"""Loading, writing and hashing task sets."""

from pathlib import Path

from pydantic import ValidationError

from eval_skeleton.modules.tasksets.core.models import TaskSet
from eval_skeleton.modules.tasksets.core.yaml_io import (
    content_hash,
    format_validation_error,
    read_yaml,
    write_yaml,
)


class TasksetValidationError(ValueError):
    """Raised when a task set file is malformed; the message names the field or id at fault."""


def load_taskset(path: str | Path) -> TaskSet:
    """Load and validate a task set from a YAML file."""
    data, error = read_yaml(path)
    if error:
        raise TasksetValidationError(error)
    if not isinstance(data, dict):
        raise TasksetValidationError("task set must be a YAML mapping with name, version, tasks")
    try:
        return TaskSet.model_validate(data)
    except ValidationError as exc:
        raise TasksetValidationError(format_validation_error(exc)) from exc


def dump_taskset(taskset: TaskSet, path: str | Path) -> None:
    """Write a task set to a YAML file."""
    write_yaml(taskset, path)


def taskset_hash(taskset: TaskSet) -> str:
    """Return the content hash of a task set, independent of file formatting."""
    return content_hash(taskset)
