"""Loading, writing and hashing rubrics."""

from pathlib import Path

from pydantic import ValidationError

from eval_skeleton.modules.tasksets.core.models import Rubric
from eval_skeleton.modules.tasksets.core.yaml_io import (
    content_hash,
    format_validation_error,
    read_yaml,
    write_yaml,
)


class RubricValidationError(ValueError):
    """Raised when a rubric file is malformed; the message names the field at fault."""


def load_rubric(path: str | Path) -> Rubric:
    """Load and validate a rubric from a YAML file."""
    data, error = read_yaml(path)
    if error:
        raise RubricValidationError(error)
    if not isinstance(data, dict):
        raise RubricValidationError(
            "rubric must be a YAML mapping with name, version, labels, judge_instructions"
        )
    try:
        return Rubric.model_validate(data)
    except ValidationError as exc:
        raise RubricValidationError(format_validation_error(exc)) from exc


def dump_rubric(rubric: Rubric, path: str | Path) -> None:
    """Write a rubric to a YAML file."""
    write_yaml(rubric, path)


def rubric_hash(rubric: Rubric) -> str:
    """Return the content hash of a rubric, independent of file formatting."""
    return content_hash(rubric)
