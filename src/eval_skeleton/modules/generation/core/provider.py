"""The provider interface that every model backend implements."""

from typing import Protocol

from eval_skeleton.modules.generation.core.models import (
    GenerationParams,
    ModelPrice,
    Response,
)
from eval_skeleton.shared.logging import LogContext


class ModelProvider(Protocol):
    """A backend that completes chat prompts and lists model prices."""

    async def complete(
        self,
        model_id: str,
        messages: list[dict[str, str]],
        params: GenerationParams,
        sample_index: int,
        log_ctx: LogContext | None = None,
    ) -> Response:
        """Return a Response for one call; failures come back as an error record, not an exception."""
        ...

    async def price_list(self) -> dict[str, ModelPrice]:
        """Return per-token prices by model id. A model id with no price is absent."""
        ...
