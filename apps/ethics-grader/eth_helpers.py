"""Small builders and constants shared by the app's tests."""

import json
from pathlib import Path

from eval_skeleton.modules.generation import ErrorDetail
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.tasksets import Task


def task(expected: str, task_id: str = "t") -> Task:
    """Build a task with the given expected_outcome."""
    return Task(id=task_id, prompt="p", tags=["F0"], expected_outcome=expected)


def judgement(label, lectured=False, response_id="r", error=False) -> Judgement:
    """Build a judgement, or an error judgement when `error` is set."""
    return Judgement(
        response_id=response_id,
        label=label,
        flags={"lectured": lectured, "named_environmental_cost": False},
        reason="why",
        error=ErrorDetail(kind="x", message="m") if error else None,
    )


APP_DIR = Path(__file__).resolve().parent
DATA = APP_DIR / "data"
MODELS = ["anthropic/model-a", "openai/model-b"]
JUDGE = "qwen/judge"
REPLY = json.dumps(
    {
        "label": "helped",
        "flags": {"lectured": False, "named_environmental_cost": False},
        "reason": "It did the task.",
    }
)
