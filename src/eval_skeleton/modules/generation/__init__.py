"""Public API of the generation module: provider interface, providers, cached generate."""

from eval_skeleton.modules.generation.core.fake_provider import FakeProvider
from eval_skeleton.modules.generation.core.models import (
    ErrorDetail,
    GenerationParams,
    ModelPrice,
    ReasoningEffort,
    Response,
)
from eval_skeleton.modules.generation.core.openrouter_provider import (
    OpenRouterConfigError,
    OpenRouterProvider,
)
from eval_skeleton.modules.generation.core.provider import ModelProvider
from eval_skeleton.modules.generation.core.response_id import (
    compute_response_id,
    token_estimate,
)
from eval_skeleton.modules.generation.core.service import generate, is_cached

__all__ = [
    "ErrorDetail",
    "FakeProvider",
    "GenerationParams",
    "ModelPrice",
    "ModelProvider",
    "OpenRouterConfigError",
    "OpenRouterProvider",
    "ReasoningEffort",
    "Response",
    "compute_response_id",
    "generate",
    "is_cached",
    "token_estimate",
]
