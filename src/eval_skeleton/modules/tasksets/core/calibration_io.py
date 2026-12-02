"""Loading and validating calibration sets (JSONL files of human labels)."""

import json
from pathlib import Path

from eval_skeleton.modules.tasksets.core.models import CalibrationItem, Rubric


class CalibrationValidationError(ValueError):
    """Raised when a calibration file is malformed; the message gives line numbers."""


def load_calibration_set(path: str | Path, rubric: Rubric) -> list[CalibrationItem]:
    """Load a calibration JSONL file and check it against the rubric label set.

    Each non-blank line is one JSON object with ``response_id`` and ``label``. All
    problems are collected so the user fixes the file in one pass, then raised as a
    single error that carries a line number per problem.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise CalibrationValidationError(f"{path}: cannot read file: {exc}") from exc

    items: list[CalibrationItem] = []
    errors: list[str] = []
    first_seen: dict[str, int] = {}

    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"line {line_no}: invalid JSON: {exc.msg}")
            continue
        if not isinstance(record, dict):
            errors.append(f"line {line_no}: expected a JSON object")
            continue

        response_id = record.get("response_id")
        label = record.get("label")
        extra = sorted(set(record) - {"response_id", "label"})
        problems: list[str] = []
        if not isinstance(response_id, str) or not response_id.strip():
            problems.append("response_id must be a non-empty string")
        if not isinstance(label, str) or label not in rubric.labels:
            problems.append(f"label {label!r} is not in the rubric labels {sorted(rubric.labels)}")
        if extra:
            problems.append(f"unexpected field: {', '.join(extra)}")
        if problems:
            errors.extend(f"line {line_no}: {p}" for p in problems)
            continue

        if response_id in first_seen:
            errors.append(
                f"line {line_no}: duplicate response_id {response_id!r} "
                f"(first seen on line {first_seen[response_id]})"
            )
            continue
        first_seen[response_id] = line_no
        items.append(CalibrationItem(response_id=response_id, label=label))

    if errors:
        raise CalibrationValidationError(f"{path}: " + "; ".join(errors))
    return items
