"""Pydantic models for task sets, rubrics and calibration items."""

from collections import Counter
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# Whitespace-only text counts as empty, so "   " cannot pass as an id or definition.
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Task(BaseModel):
    """One prompt to send to the candidate models."""

    model_config = ConfigDict(extra="forbid")

    id: NonEmptyStr
    prompt: NonEmptyStr
    tags: list[str]
    expected_outcome: str | None = None


class TaskSet(BaseModel):
    """A named, versioned list of tasks."""

    model_config = ConfigDict(extra="forbid")

    name: NonEmptyStr
    version: NonEmptyStr
    tasks: Annotated[list[Task], Field(min_length=1)]

    @model_validator(mode="after")
    def _unique_task_ids(self) -> "TaskSet":
        """Reject duplicate task ids, naming each duplicated id."""
        counts = Counter(task.id for task in self.tasks)
        duplicates = [task_id for task_id, n in counts.items() if n > 1]
        if duplicates:
            raise ValueError(f"duplicate task id: {', '.join(duplicates)}")
        return self


class Rubric(BaseModel):
    """A closed label set, optional flags and the judge instructions."""

    model_config = ConfigDict(extra="forbid")

    name: NonEmptyStr
    version: NonEmptyStr
    labels: dict[str, str]
    flags: dict[str, str] = Field(default_factory=dict)
    judge_instructions: NonEmptyStr

    @model_validator(mode="after")
    def _valid_labels_and_flags(self) -> "Rubric":
        """Check label count, non-empty names and definitions, and label/flag name clashes."""
        if len(self.labels) < 2:
            raise ValueError("labels: a rubric needs at least two labels")
        for kind, mapping in (("label", self.labels), ("flag", self.flags)):
            for name, definition in mapping.items():
                if not name.strip():
                    raise ValueError(f"{kind} name must not be empty")
                if not definition.strip():
                    raise ValueError(f"{kind} '{name}' has an empty definition")
        clashes = sorted(set(self.labels) & set(self.flags))
        if clashes:
            raise ValueError(f"flag named like a label: {', '.join(clashes)}")
        return self


class CalibrationItem(BaseModel):
    """A human label for one response, used to calibrate the judge."""

    model_config = ConfigDict(extra="forbid")

    response_id: str
    label: str
