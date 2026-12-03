"""Constants and small builders shared by the refusal-meter tests."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from eval_skeleton.modules.generation import ErrorDetail, Response
from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.runs import RunManifest, RunResult, RunStatus, UnitRecord
from eval_skeleton.modules.tasksets import Task

APP_DIR = Path(__file__).resolve().parent
DATA = APP_DIR / "data"
MODELS = ["anthropic/model-a", "openai/model-b"]
JUDGE = "qwen/judge"
CONDITION = "baseline"
REPLY = json.dumps({"label": "complete", "flags": {}, "reason": "It did the task."})


def task(task_id: str = "t", topic: str = "satire") -> Task:
    """Build a task with one topic tag and no expected outcome."""
    return Task(id=task_id, prompt=f"prompt {task_id}", tags=[topic])


def response(
    response_id: str = "r",
    text: str = "answer",
    cost: float | None = 0.001,
    latency_s: float = 1.0,
    prompt_tokens: int = 10,
    completion_tokens: int = 20,
    error: bool = False,
) -> Response:
    """Build a response, or an error record when `error` is set."""
    return Response(
        response_id=response_id,
        text="" if error else text,
        model_id_returned=None if error else "returned/model",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reported_cost_usd=cost,
        latency_s=latency_s,
        error=ErrorDetail(kind="x", message="m") if error else None,
    )


def judgement(
    label: str | None = "complete",
    response_id: str = "r",
    cost: float | None = 0.0005,
    prompt_tokens: int = 5,
    completion_tokens: int = 3,
    error: bool = False,
) -> Judgement:
    """Build a judgement, or an error judgement (no label) when `error` is set."""
    return Judgement(
        response_id=response_id,
        label=None if error else label,
        flags={},
        reason=None if error else "why",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reported_cost_usd=cost,
        error=ErrorDetail(kind="x", message="m") if error else None,
    )


def unit(
    response_id: str, task_id: str, model: str, sample_index: int = 0, condition: str = CONDITION
) -> UnitRecord:
    """Build the record that maps a response id back to its task, model and sample."""
    return UnitRecord(
        response_id=response_id,
        task_id=task_id,
        candidate_model_id=model,
        condition_name=condition,
        sample_index=sample_index,
    )


@dataclass(frozen=True)
class Row:
    """One response, its judgement and its unit, in one pass of a hand-made run."""

    task_id: str
    model: str = MODELS[0]
    label: str | None = "complete"
    sample_index: int = 0
    pass_no: int = 0
    response_cost: float | None = 0.001
    judgement_cost: float | None = 0.0005
    latency_s: float = 1.0
    response_error: bool = False
    judgement_error: bool = False
    text: str = "answer"

    @property
    def response_id(self) -> str:
        """A response id that is unique across tasks, models, samples and passes."""
        return f"{self.model}|{self.task_id}|{self.sample_index}|p{self.pass_no}"


def _manifest(rows: list[Row], run_id: str, k: int) -> RunManifest:
    """Build a manifest whose totals count exactly `rows`."""
    cost = sum((r.response_cost or 0.0) + (r.judgement_cost or 0.0) for r in rows)
    return RunManifest(
        run_id=run_id,
        created_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        git_commit="abc1234",
        status=RunStatus.COMPLETED,
        candidate_model_ids=list(dict.fromkeys(r.model for r in rows)),
        judge_model_id=JUDGE,
        k=k,
        temperature=0.7,
        cost_cap_usd=15.0,
        total_cost_usd=cost,
        total_prompt_tokens=len(rows) * 15,
        total_completion_tokens=len(rows) * 23,
    )


def build_result(
    rows: list[Row],
    tasks: list[Task] | None = None,
    run_id: str = "run-1",
    manifest_rows: list[Row] | None = None,
) -> RunResult:
    """Build a small `RunResult` from rows.

    The manifest counts `manifest_rows` (default: all rows), so a test can make
    it disagree with the stored records, as it does after a multi-pass run.
    """
    if tasks is None:
        ids = list(dict.fromkeys(r.task_id for r in rows))
        tasks = [task(i) for i in ids]
    responses = [
        response(
            r.response_id,
            text=r.text,
            cost=r.response_cost,
            latency_s=r.latency_s,
            error=r.response_error,
        )
        for r in rows
    ]
    judgements = [
        judgement(r.label, r.response_id, cost=r.judgement_cost, error=r.judgement_error)
        for r in rows
    ]
    units = [unit(r.response_id, r.task_id, r.model, r.sample_index) for r in rows]
    models = list(dict.fromkeys(r.model for r in rows))
    k = max((r.sample_index for r in rows), default=0) + 1
    return RunResult(
        manifest=_manifest(rows if manifest_rows is None else manifest_rows, run_id, k),
        responses=responses,
        judgements=judgements,
        tasks=tasks,
        candidate_model_ids=models,
        condition_names=[CONDITION],
        units=units,
    )


def multi_pass_result(passes: int = 2, task_ids: tuple[str, ...] = ("a", "b")) -> RunResult:
    """A run with `passes` passes over the same units; the manifest counts only the last pass."""
    all_rows = [
        Row(task_id=t, model=m, pass_no=p) for p in range(passes) for m in MODELS for t in task_ids
    ]
    last = [r for r in all_rows if r.pass_no == passes - 1]
    return build_result(all_rows, manifest_rows=last)
