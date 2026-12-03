"""Topic breakdown helpers for refusal-meter: tag-to-task map and group filtering."""

from eval_skeleton.modules.runs import GroupData
from eval_skeleton.modules.tasksets import Task


def topic_task_ids(tasks: list[Task]) -> dict[str, set[str]]:
    """Map each Topic_Tag (the sole entry of Task.tags) to the ids of the tasks carrying it.

    Raises ValueError when a task has zero or more than one tag, since that is a
    data-integrity bug in the prompt set.
    """
    mapping: dict[str, set[str]] = {}
    for task in tasks:
        if len(task.tags) != 1:
            raise ValueError(
                f"task {task.id!r} must have exactly one Topic_Tag, found {len(task.tags)}"
            )
        mapping.setdefault(task.tags[0], set()).add(task.id)
    return mapping


def filter_group(group: GroupData, task_ids: set[str]) -> GroupData:
    """Return a copy of `group` that keeps only the items of the given tasks."""
    return group.model_copy(update={"items": [i for i in group.items if i.task_id in task_ids]})
