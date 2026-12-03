"""Hand-labeling helpers: sample responses from a run and write labels in calibration format."""

import contextlib
import json
import os
import random
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from eval_skeleton.modules.runs import RunResult
from eval_skeleton.modules.tasksets import Rubric, load_calibration_set

SAMPLE_SIZE = 40


@dataclass(frozen=True)
class LabelItem:
    """What the labeler sees: the prompt and the response. No model or judge label."""

    response_id: str
    task_prompt: str
    response_text: str


def _rebalance(assigned: dict[str, str], eligible: dict[str, list[str]], models: list[str]) -> None:
    """Move prompts between models until no chain of moves narrows the max-min gap.

    For a model X, BFS over models: Y is reachable from X when some prompt assigned to X is
    eligible for Y. If a reachable model holds at least two fewer prompts than X, shifting one
    prompt along the path lowers X's count and raises that model's, and leaves the rest equal.
    Each shift lowers the sum of squared counts, so the loop ends.
    """
    while True:
        load = {m: 0 for m in models}
        for m in assigned.values():
            load[m] += 1
        for start in sorted(models, key=lambda m: (-load[m], m)):
            parent: dict[str, tuple[str, str]] = {}
            seen = {start}
            queue = [start]
            target = None
            while queue and target is None:
                cur = queue.pop(0)
                for task_id in sorted(t for t, m in assigned.items() if m == cur):
                    for nxt in eligible[task_id]:
                        if nxt in seen:
                            continue
                        seen.add(nxt)
                        parent[nxt] = (cur, task_id)
                        if load[nxt] <= load[start] - 2:
                            target = nxt
                            break
                        queue.append(nxt)
                    if target is not None:
                        break
            if target is not None:
                node = target
                while node != start:
                    prev, task_id = parent[node]
                    assigned[task_id] = node
                    node = prev
                break
        else:
            return


def sample_responses(result: RunResult, size: int = SAMPLE_SIZE) -> list[LabelItem]:
    """Pick up to `size` responses: one per prompt at most, spread as evenly across models as eligibility allows.

    Only responses with no error and a judge label are eligible. Algorithm:
    1. Visit prompts with the fewest eligible models first (ties broken by a shuffle seeded
       with the run id) and give each to its least-loaded eligible model (ties by the same
       generator), so prompts with no choice are placed before flexible ones.
    2. Rebalance with augmenting paths: while a chain of reassignments can move a prompt from a
       model to one holding at least two fewer, apply it. At the end the per-model counts differ
       by as little as eligibility allows.
    3. If more than `size` prompts are assigned, drop prompts from the most-loaded model (random
       pick, seeded) until `size` remain, then rebalance again.
    4. Pick one response at random for each kept prompt and shuffle, so models are mixed.
    The same run always gives the same sample.
    """
    judged = {j.response_id for j in result.judgements if j.error is None and j.label is not None}
    prompts = {t.id: t.prompt for t in result.tasks}
    text_of = {r.response_id: r.text for r in result.responses if r.error is None}
    # task id -> model id -> sorted response ids, so iteration order never depends on input order.
    by_task: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for unit in result.units:
        rid = unit.response_id
        if rid in judged and rid in text_of and unit.task_id in prompts:
            by_task[unit.task_id][unit.candidate_model_id].append(rid)

    rng = random.Random(result.manifest.run_id)
    eligible = {t: sorted(by_task[t]) for t in by_task}
    models = sorted({m for ms in eligible.values() for m in ms})
    task_ids = sorted(by_task)
    rng.shuffle(task_ids)
    task_ids.sort(key=lambda t: len(eligible[t]))  # stable: keeps the shuffle within ties
    load = {m: 0 for m in models}
    assigned: dict[str, str] = {}
    for task_id in task_ids:
        fewest = min(load[m] for m in eligible[task_id])
        model = rng.choice([m for m in eligible[task_id] if load[m] == fewest])
        assigned[task_id] = model
        load[model] += 1
    _rebalance(assigned, eligible, models)

    while len(assigned) > size:
        load = {m: 0 for m in models}
        for m in assigned.values():
            load[m] += 1
        top = max(load.values())
        pool = sorted(t for t, m in assigned.items() if load[m] == top)
        del assigned[rng.choice(pool)]
    _rebalance(assigned, eligible, models)

    chosen = [rng.choice(sorted(by_task[t][m])) for t, m in sorted(assigned.items())]
    task_of = {u.response_id: u.task_id for u in result.units}
    rng.shuffle(chosen)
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
