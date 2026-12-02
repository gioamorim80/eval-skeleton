"""HTTP client with retry and backoff (technical capability only).

``send_with_retry`` takes no model id, task id, condition or sample index, and
its log records name only the status, the attempt and the delay.
"""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass

import httpx

from eval_skeleton.shared.logging import LogContext, get_logger, log

__all__ = [
    "BACKOFF_BASE_S",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_S",
    "RetryExhaustedError",
    "build_async_client",
    "send_with_retry",
]

DEFAULT_TIMEOUT_S = 60.0
DEFAULT_MAX_RETRIES = 3
BACKOFF_BASE_S = 1.0

_logger = get_logger("shared.http")


@dataclass(frozen=True, slots=True)
class RetryExhaustedError:
    """Returned, never raised, when the last attempt still failed with a retryable error.

    ``status_code`` is the last HTTP status, or None when the last attempt timed out.
    """

    attempts: int
    status_code: int | None = None
    timed_out: bool = False


def build_async_client(timeout_s: float = DEFAULT_TIMEOUT_S) -> httpx.AsyncClient:
    """Return an ``httpx.AsyncClient`` whose requests time out after ``timeout_s`` seconds."""
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout_s))


def _is_retryable_status(status: int) -> bool:
    """Return True for 429 and any 5xx; other 4xx are final."""
    return status == 429 or 500 <= status <= 599


def _backoff_delay(attempt: int) -> float:
    """Return ``base * 2**attempt`` plus random jitter in ``[0, base]`` seconds."""
    return BACKOFF_BASE_S * 2**attempt + random.uniform(0, BACKOFF_BASE_S)


async def send_with_retry(
    client: httpx.AsyncClient,
    request: httpx.Request,
    *,
    max_retries: int = DEFAULT_MAX_RETRIES,
    log_ctx: LogContext | None = None,
) -> httpx.Response | RetryExhaustedError:
    """Send ``request``, retrying 429, 5xx and timeouts with exponential backoff and jitter.

    Makes up to ``max_retries + 1`` attempts. Any other response, including a
    4xx, is returned at once. After the last retry a ``RetryExhaustedError`` is
    returned instead of raising.
    """
    attempts = max_retries + 1
    for attempt in range(attempts):
        status: int | None = None
        timed_out = False
        try:
            response = await client.send(request)
        except httpx.TimeoutException:
            timed_out = True
        else:
            if not _is_retryable_status(response.status_code):
                return response
            status = response.status_code
            await response.aclose()

        if attempt == max_retries:
            log(
                _logger,
                logging.WARNING,
                f"retries exhausted status={status if status is not None else 'timeout'} attempt={attempt + 1}",
                log_ctx,
            )
            return RetryExhaustedError(attempts=attempts, status_code=status, timed_out=timed_out)

        delay = _backoff_delay(attempt)
        log(
            _logger,
            logging.WARNING,
            f"retrying status={status if status is not None else 'timeout'} attempt={attempt + 1} delay={delay:.2f}s",
            log_ctx,
        )
        await asyncio.sleep(delay)
    raise AssertionError("unreachable")  # pragma: no cover
