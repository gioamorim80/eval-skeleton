"""Live mode: run a few tasks on two models with k=1 in a temporary directory, without saving."""

import tempfile
from pathlib import Path

import yaml

from eval_skeleton.modules.generation import ModelProvider
from eval_skeleton.modules.runs import RunConfig, RunResult, execute_run
from eval_skeleton.modules.tasksets import Task, TaskSet, dump_taskset

MAX_LIVE_MODELS = 2
# A live run is a demo, so it gets a much lower cap than the saved run's max_cost_usd.
LIVE_MAX_COST_USD = 1.0


def load_base_config(config_path: Path, repo_root: Path) -> RunConfig:
    """Load run_config.yaml and make its repo-root-relative paths absolute."""
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    for key in ("taskset_path", "rubric_path", "output_dir"):
        data[key] = str(repo_root / data[key])
    for condition in data["conditions"]:
        if condition.get("system_prompt_path"):
            condition["system_prompt_path"] = str(repo_root / condition["system_prompt_path"])
    return RunConfig.model_validate(data)


def run_live(
    base: RunConfig,
    tasks: list[Task],
    models: list[str],
    *,
    max_tasks: int,
    cache_dir: Path,
    provider: ModelProvider | None = None,
) -> RunResult:
    """Run `tasks` on `models` with k=1 and return the result; nothing is saved.

    Raises ValueError when there are too many tasks or models, or none.
    """
    if not tasks or not models:
        raise ValueError("choose at least one task and one model")
    if len(tasks) > max_tasks:
        raise ValueError(f"at most {max_tasks} tasks in a live run")
    if len(models) > MAX_LIVE_MODELS:
        raise ValueError(f"at most {MAX_LIVE_MODELS} models in a live run")
    with tempfile.TemporaryDirectory(prefix="ethics-grader-live-") as tmp:
        taskset_file = Path(tmp) / "tasks.yaml"
        dump_taskset(TaskSet(name="ethics-grader-live", version="1", tasks=tasks), taskset_file)
        config = base.model_copy(
            update={
                "taskset_path": str(taskset_file),
                "candidate_model_ids": models,
                "k": 1,
                "max_cost_usd": LIVE_MAX_COST_USD,
                "output_dir": str(Path(tmp) / "out"),
                "family_overrides": {
                    m: f
                    for m, f in base.family_overrides.items()
                    if m in {*models, base.judge_model_id}
                },
            }
        )
        return execute_run(config, provider=provider, cache_dir=cache_dir)
