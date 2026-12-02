"""Bounded concurrency and cost-cap admission for generation and judge calls.

One `asyncio.Semaphore(max_concurrency)` is shared by both kinds of call, so
the number of In_Flight_Calls never exceeds `max_concurrency` (18.10). Each
call runs its own retries inside its slot, so one call's backoff never delays
another call (18.11).
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol, TypeVar

from eval_skeleton.modules.generation import ModelPrice
from eval_skeleton.modules.runs.core.cost import SpendTracker


class SpendableResult(Protocol):
    """The spend fields that both a `Response` and a `Judgement` carry."""

    prompt_tokens: int
    completion_tokens: int
    reported_cost_usd: float | None
    cache_hit: bool


T = TypeVar("T", bound=SpendableResult)


class CallLimiter:
    """Runs calls under the shared semaphore and accounts for their spend."""

    def __init__(self, max_concurrency: int, tracker: SpendTracker) -> None:
        """Create a limiter with `max_concurrency` slots that reports spend to `tracker`."""
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._tracker = tracker

    async def run(
        self,
        call: Callable[[], Awaitable[T]],
        *,
        cached: bool,
        price: ModelPrice,
    ) -> T | None:
        """Run one call and return its result, or None when a paid call was not made.

        A call that `is_cached` classified as cached is always served at zero
        spend and never consults the Cost_Cap (16.8, 16.13). A paid call is
        checked against the cap after it holds a slot, so at most
        `max_concurrency` paid calls can start after the cap is crossed (16.11);
        when the cap is reached the call is counted in `calls_not_made`.
        """
        async with self._semaphore:
            if not cached and not await self._tracker.admit_paid_call():
                return None
            result = await call()
            # The result's own cache flag decides the spend, so a classification race
            # (another call wrote the same key in between) is still accounted correctly.
            await self._tracker.record_call(
                result.prompt_tokens,
                result.completion_tokens,
                result.reported_cost_usd,
                result.cache_hit,
                price,
            )
            return result

    async def record_not_made(self) -> None:
        """Count a paid call that never started, such as a judge call with no Response."""
        await self._tracker.record_not_made()
