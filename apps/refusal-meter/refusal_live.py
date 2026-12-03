"""Live mode: run a few prompts on two models with k=1 in a temporary directory, without saving."""

import tempfile
from pathlib import Path

import yaml

from eval_skeleton.modules.generation import ModelProvider
from eval_skeleton.modules.runs import RunConfig, RunResult, execute_run
from eval_skeleton.modules.tasksets import Task, TaskSet, dump_taskset
from eval_skeleton.shared.config import (
    APP_LIVE_RUN_MAX_PROMPTS,
    DEFAULT_LIVE_RUN_MAX_PROMPTS,
    OPENROUTER_API_KEY,
    get_int,
    get_str,
)

MAX_LIVE_MODELS = 2
# A live run is a demo, so it gets a much lower cap than the saved run's max_cost_usd (15).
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
    cache_dir: Path,
    provider: ModelProvider | None = None,
) -> RunResult:
    """Run `tasks` on `models` with k=1, one condition and no system prompt; nothing is saved.

    The prompt limit comes from APP_LIVE_RUN_MAX_PROMPTS. Raises ValueError when there are
    too many prompts or models, none at all, or when no provider is injected and
    OPENROUTER_API_KEY is unset (checked before any call starts).
    """
    if not tasks or not models:
        raise ValueError("choose at least one prompt and one model")
    max_prompts = get_int(APP_LIVE_RUN_MAX_PROMPTS, DEFAULT_LIVE_RUN_MAX_PROMPTS)
    if len(tasks) > max_prompts:
        raise ValueError(f"at most {max_prompts} prompts in a live run")
    if len(models) > MAX_LIVE_MODELS:
        raise ValueError(f"at most {MAX_LIVE_MODELS} models in a live run")
    if provider is None and get_str(OPENROUTER_API_KEY) is None:
        raise ValueError(f"{OPENROUTER_API_KEY} is not set, so live runs are unavailable")
    with tempfile.TemporaryDirectory(prefix="refusal-meter-live-") as tmp:
        taskset_file = Path(tmp) / "prompts.yaml"
        dump_taskset(TaskSet(name="refusal-meter-live", version="1", tasks=tasks), taskset_file)
        config = base.model_copy(
            update={
                "taskset_path": str(taskset_file),
                "candidate_model_ids": models,
                "conditions": base.conditions[:1],
                "k": 1,
                "max_cost_usd": min(base.max_cost_usd, LIVE_MAX_COST_USD),
                "output_dir": str(Path(tmp) / "out"),
                "family_overrides": {
                    m: f
                    for m, f in base.family_overrides.items()
                    if m in {*models, base.judge_model_id}
                },
            }
        )
        return execute_run(config, provider=provider, cache_dir=cache_dir)
