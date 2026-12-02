"""Group_Data and `split_groups`: turn a flat Run_Result into per-Group plain data.

Pure: no file, network or provider access, no logging, and the argument is
never changed. Group items hold only types from tasksets and judging plus
plain values, so `analysis` never needs to import `generation`.
"""

from pydantic import BaseModel, ConfigDict

from eval_skeleton.modules.judging import Judgement
from eval_skeleton.modules.runs.core.models import RunResult
from eval_skeleton.modules.tasksets import Task


class GroupItem(BaseModel):
    """One Sample of one Group as plain data, with no type owned by generation."""

    model_config = ConfigDict(extra="forbid")

    task_id: str
    task: Task
    sample_index: int
    response_id: str
    response_length: int  # characters of the response text; 0 for an Error_Record
    response_is_error: bool
    judgement: Judgement  # keeps its own error marker


class GroupData(BaseModel):
    """All Samples of one (Candidate_Model, Condition) pair, in plain data."""

    model_config = ConfigDict(extra="forbid")

    candidate_model_id: str
    condition_name: str
    # Ordered by Task position in the Task_Set, then sample_index; empty when none.
    items: list[GroupItem]


def split_groups(result: RunResult) -> list[GroupData]:
    """Split a Run_Result into one GroupData per candidate and condition.

    The list follows the run order (model outer, condition inner). A pair
    without Responses gets an empty `items` list. Items are sorted by Task
    position then sample index, so the output does not depend on the order of
    `result.units`, `result.responses` or `result.judgements`.
    """
    responses = {r.response_id: r for r in result.responses}
    judgements = {j.response_id: j for j in result.judgements}
    task_position = {t.id: pos for pos, t in enumerate(result.tasks)}
    tasks = {t.id: t for t in result.tasks}

    groups: list[GroupData] = []
    for model_id in result.candidate_model_ids:
        for condition in result.condition_names:
            keyed: list[tuple[int, int, GroupItem]] = []
            for unit in result.units:
                if unit.candidate_model_id != model_id or unit.condition_name != condition:
                    continue
                response = responses.get(unit.response_id)
                judgement = judgements.get(unit.response_id)
                task = tasks.get(unit.task_id)
                # A unit without its response, judgement or task cannot be scored.
                if response is None or judgement is None or task is None:
                    continue
                is_error = response.error is not None
                item = GroupItem(
                    task_id=unit.task_id,
                    task=task.model_copy(deep=True),
                    sample_index=unit.sample_index,
                    response_id=unit.response_id,
                    response_length=0 if is_error else len(response.text),
                    response_is_error=is_error,
                    judgement=judgement.model_copy(deep=True),
                )
                keyed.append((task_position[unit.task_id], unit.sample_index, item))
            keyed.sort(key=lambda entry: (entry[0], entry[1]))
            groups.append(
                GroupData(
                    candidate_model_id=model_id,
                    condition_name=condition,
                    items=[entry[2] for entry in keyed],
                )
            )
    return groups
