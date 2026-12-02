"""Shared fixtures and helpers for the runs tests."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

import pytest

from eval_skeleton.modules.generation import FakeProvider
from eval_skeleton.modules.runs import RunConfig
from eval_skeleton.modules.runs.core.models import load_run_config

FIXTURES_DIR = Path(__file__).parent / "fixtures"
EXAMPLE_CONFIG_PATH = FIXTURES_DIR / "run_config.yaml"


@dataclass(frozen=True)
class Workspace:
    """A temporary workspace: cache root and run output directory."""

    root: Path
    cache_dir: Path
    output_dir: Path


class RecordingProvider(FakeProvider):
    """A FakeProvider that counts calls and tracks the peak of simultaneous calls."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Pass settings to FakeProvider and start the counters at zero."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.call_count = 0
        self.calls_by_model: dict[str, int] = {}
        self.in_flight = 0
        self.peak_in_flight = 0

    async def complete(self, model_id, messages, params, sample_index, log_ctx=None):
        """Record the call, yield once so overlapping calls are visible, then delegate."""
        self.call_count += 1
        self.calls_by_model[model_id] = self.calls_by_model.get(model_id, 0) + 1
        self.in_flight += 1
        self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0)
            return await super().complete(model_id, messages, params, sample_index, log_ctx)
        finally:
            self.in_flight -= 1


@pytest.fixture
def fixtures_dir() -> Path:
    """Directory holding the example task set, rubric, system prompt and run config."""
    return FIXTURES_DIR


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    """Create empty cache and output directories under a temporary root."""
    cache_dir = tmp_path / "cache"
    output_dir = tmp_path / "results"
    cache_dir.mkdir()
    output_dir.mkdir()
    return Workspace(root=tmp_path, cache_dir=cache_dir, output_dir=output_dir)


def load_example_config(output_dir: Path, **overrides: object) -> RunConfig:
    """Load the example config with fixture paths made absolute and `output_dir` replaced.

    Paths in the YAML are relative to the file; `execute_run` resolves them against the
    working directory, so they are made absolute here. `overrides` replace top-level fields.
    """
    config = load_run_config(EXAMPLE_CONFIG_PATH)
    update: dict[str, object] = {
        "taskset_path": str(FIXTURES_DIR / config.taskset_path),
        "rubric_path": str(FIXTURES_DIR / config.rubric_path),
        "conditions": [
            c.model_copy(
                update={
                    "system_prompt_path": (
                        str(FIXTURES_DIR / c.system_prompt_path) if c.system_prompt_path else None
                    )
                }
            )
            for c in config.conditions
        ],
        "output_dir": str(output_dir),
    }
    update.update(overrides)
    return RunConfig.model_validate({**config.model_dump(), **update})


@pytest.fixture
def example_config(workspace: Workspace) -> RunConfig:
    """The example config pointed at the temporary workspace."""
    return load_example_config(workspace.output_dir)


@pytest.fixture
def recording_provider(example_config: RunConfig) -> RecordingProvider:
    """A RecordingProvider built from the example config's fake_provider block."""
    settings = example_config.fake_provider
    assert settings is not None
    return RecordingProvider(
        seed=settings.seed,
        failure_rate=settings.failure_rate,
        prices=settings.prices,
        reports_cost=settings.reports_cost,
    )
