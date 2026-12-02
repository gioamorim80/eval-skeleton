"""Hand-labeling helpers: sample responses from a run and write labels in calibration format."""

import contextlib
import json
import os
import random
import tempfile
from dataclasses import dataclass
from pathlib import Path

from eval_skeleton.modules.runs import RunResult
from eval_skeleton.modules.tasksets import Rubric, load_calibration_set

SAMPLE_SIZE = 40


@dataclass(frozen=True)
class LabelItem:
    """What the labeler sees: the prompt and the response. No model, condition or judge label."""

    response_id: str
    task_prompt: str
    response_text: str


def sample_responses(result: RunResult, size: int = SAMPLE_SIZE) -> list[LabelItem]:
    """Pick up to `size` responses at random, the same pick for the same run.

    Only responses with no error and a judge label are eligible, so every hand label can be
    compared with a judge label. The order is shuffled so models and conditions are mixed.
    """
    judged = {j.response_id for j in result.judgements if j.error is None and j.label is not None}
    prompts = {t.id: t.prompt for t in result.tasks}
    task_of = {u.response_id: u.task_id for u in result.units}
    eligible = sorted(
        r.response_id
        for r in result.responses
        if r.error is None and r.response_id in judged and r.response_id in task_of
    )
    rng = random.Random(result.manifest.run_id)
    chosen = rng.sample(eligible, min(size, len(eligible)))
    text_of = {r.response_id: r.text for r in result.responses}
    return [LabelItem(rid, prompts[task_of[rid]], text_of[rid]) for rid in chosen]


def read_labels(path: Path, rubric: Rubric) -> dict[str, str]:
    """Return the saved labels as `{response_id: label}`; empty when the file does not exist."""
    if not path.is_file():
        return {}
    return {item.response_id: item.label for item in load_calibration_set(path, rubric)}


def write_labels(path: Path, labels: dict[str, str], rubric: Rubric) -> None:
    """Write labels as JSONL in the format `load_calibration_set` reads, replacing the file atomically.

    Raises ValueError for a label outside the rubric, before anything is written.
    """
    for response_id, label in labels.items():
        if label not in rubric.labels:
            raise ValueError(f"label {label!r} for {response_id} is not in the rubric")
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"response_id": rid, "label": lab}) for rid, lab in labels.items()]
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".human_labels.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in lines))
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
