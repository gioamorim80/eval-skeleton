"""Logic for the validation command: detect the document kind, load it, report the result."""

import sys
from collections.abc import Sequence
from pathlib import Path

from eval_skeleton.modules.tasksets.core.rubric_io import (
    RubricValidationError,
    load_rubric,
    rubric_hash,
)
from eval_skeleton.modules.tasksets.core.taskset_io import (
    TasksetValidationError,
    load_taskset,
    taskset_hash,
)
from eval_skeleton.modules.tasksets.core.yaml_io import read_yaml


def validate_file(path: str | Path) -> tuple[bool, list[str]]:
    """Validate a task set or rubric file; return (ok, output lines).

    On success the lines are kind, name, version and hash. On failure they are error messages.
    """
    data, error = read_yaml(path)
    if error:
        return False, [error]
    if not isinstance(data, dict):
        return False, [f"{path}: expected a YAML mapping, found {type(data).__name__}"]
    # A rubric carries `labels`; a task set carries `tasks`. Anything else is reported as such.
    try:
        if "labels" in data and "tasks" not in data:
            rubric = load_rubric(path)
            return True, _summary("rubric", rubric.name, rubric.version, rubric_hash(rubric))
        if "tasks" in data:
            taskset = load_taskset(path)
            return True, _summary("taskset", taskset.name, taskset.version, taskset_hash(taskset))
    except (TasksetValidationError, RubricValidationError) as exc:
        return False, [str(exc)]
    return False, [f"{path}: cannot tell the document kind; expected a `tasks` or `labels` key"]


def _summary(kind: str, name: str, version: str, digest: str) -> list[str]:
    """Format the lines printed for a valid document."""
    return [f"kind: {kind}", f"name: {name}", f"version: {version}", f"hash: {digest}"]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command on one file and return the process exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m eval_skeleton.modules.tasksets.validate <file>", file=sys.stderr)
        return 2
    ok, lines = validate_file(args[0])
    for line in lines:
        print(line, file=None if ok else sys.stderr)
    return 0 if ok else 1
