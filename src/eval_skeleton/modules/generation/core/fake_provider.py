"""A deterministic, offline provider for tests and demos."""

import hashlib
import json
import logging
import math
import random

from eval_skeleton.modules.generation.core.models import (
    ErrorDetail,
    GenerationParams,
    ModelPrice,
    Response,
)
from eval_skeleton.modules.generation.core.response_id import token_estimate
from eval_skeleton.shared.logging import LogContext

_logger = logging.getLogger("eval_skeleton.generation")

_WORDS = (
    "alpha",
    "bravo",
    "charlie",
    "delta",
    "echo",
    "foxtrot",
    "golf",
    "hotel",
    "india",
    "juliet",
    "kilo",
    "lima",
    "mike",
    "november",
    "oscar",
    "papa",
)
# Upper bound on the natural length of a fake reply, before the max_tokens cap.
_MAX_NATURAL_CHARS = 600


class FakeProvider:
    """Offline provider whose output is a pure function of its inputs and seed.

    Text, latency and failure decisions come from local `random.Random`
    instances seeded by SHA-256 of the canonical call inputs, never from global
    random state, call order or Python's salted `hash`.
    """

    def __init__(
        self,
        seed: int,
        failure_rate: float = 0.0,
        scripted_failures: dict[str, ErrorDetail] | None = None,
        scripted_judge_replies: dict[str, str] | None = None,
        prices: dict[str, ModelPrice] | None = None,
        reports_cost: dict[str, bool] | None = None,
    ) -> None:
        """Store the configuration; the dict arguments are copied so callers cannot mutate it later.

        `scripted_failures` and `scripted_judge_replies` are keyed by model id.
        A model id missing from `reports_cost` reports no cost.
        """
        self.seed = seed
        self.failure_rate = failure_rate
        self.scripted_failures = dict(scripted_failures or {})
        self.scripted_judge_replies = dict(scripted_judge_replies or {})
        self.prices = dict(prices or {})
        self.reports_cost = dict(reports_cost or {})

    def _derived_seed(
        self,
        tag: str,
        model_id: str,
        messages: list[dict[str, str]],
        params: GenerationParams,
        sample_index: int,
    ) -> int:
        """Return an integer seed from SHA-256 of the canonical call inputs plus a purpose tag."""
        payload = json.dumps(
            [tag, self.seed, model_id, messages, params.model_dump(), sample_index],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return int.from_bytes(hashlib.sha256(payload.encode("utf-8")).digest(), "big")

    def _error(
        self, model_id: str, detail: ErrorDetail, response_id: str, latency_s: float
    ) -> Response:
        """Build an error record with zero tokens and no reported cost."""
        return Response(
            response_id=response_id,
            text="",
            model_id_returned=None,
            prompt_tokens=0,
            completion_tokens=0,
            reported_cost_usd=None,
            latency_s=latency_s,
            error=detail,
        )

    async def complete(
        self,
        model_id: str,
        messages: list[dict[str, str]],
        params: GenerationParams,
        sample_index: int,
        log_ctx: LogContext | None = None,
    ) -> Response:
        """Return a deterministic Response, or an error record for a scripted or rate-based failure."""
        text_seed = self._derived_seed("text", model_id, messages, params, sample_index)
        # The provider does not know the task id, so the id is a placeholder that `generate` rebinds.
        response_id = hashlib.sha256(str(text_seed).encode("ascii")).hexdigest()[:16]
        rng = random.Random(text_seed)
        latency_s = round(0.05 + rng.random() * 0.45, 6)

        if model_id in self.scripted_failures:
            return self._error(model_id, self.scripted_failures[model_id], response_id, latency_s)

        failure_seed = self._derived_seed("failure", model_id, messages, params, sample_index)
        if random.Random(failure_seed).random() < self.failure_rate:
            detail = ErrorDetail(kind="fake_failure", message="Simulated failure from FakeProvider")
            return self._error(model_id, detail, response_id, latency_s)

        if model_id in self.scripted_judge_replies:
            text = self.scripted_judge_replies[model_id]
        else:
            target = rng.randint(1, _MAX_NATURAL_CHARS)
            pieces: list[str] = []
            length = 0
            while length < target:
                word = rng.choice(_WORDS)
                pieces.append(word)
                length += len(word) + 1
            text = " ".join(pieces)
        text = text[: 4 * params.max_tokens]

        prompt_tokens = token_estimate(messages)
        completion_tokens = math.ceil(len(text) / 4)
        reported_cost: float | None = None
        price = self.prices.get(model_id)
        if self.reports_cost.get(model_id, False) and price is not None:
            reported_cost = (
                prompt_tokens * price.prompt_usd_per_token
                + completion_tokens * price.completion_usd_per_token
            )
        return Response(
            response_id=response_id,
            text=text,
            model_id_returned=model_id,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reported_cost_usd=reported_cost,
            latency_s=latency_s,
        )

    async def price_list(self) -> dict[str, ModelPrice]:
        """Return exactly the configured prices; unconfigured model ids have no entry."""
        return dict(self.prices)
