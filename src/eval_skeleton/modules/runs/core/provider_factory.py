"""Build the model provider that a Run_Config selects."""

from eval_skeleton.modules.generation import (
    FakeProvider,
    ModelProvider,
    OpenRouterProvider,
)
from eval_skeleton.modules.runs.core.models import RunConfig


def build_provider(config: RunConfig) -> ModelProvider:
    """Return a FakeProvider or an OpenRouterProvider according to ``config.provider``.

    The fake settings are unpacked into plain keyword arguments because
    `generation` cannot import the settings model from `runs`. The provider's
    price list and reported cost then feed the cost cap (16.10).
    """
    if config.provider == "fake":
        settings = config.fake_provider
        # RunConfig validation guarantees the block exists for "fake"; this guards direct misuse.
        if settings is None:
            raise ValueError("fake_provider settings are required when provider is 'fake'")
        return FakeProvider(
            seed=settings.seed,
            failure_rate=settings.failure_rate,
            prices=settings.prices,
            reports_cost=settings.reports_cost,
        )
    return OpenRouterProvider()
