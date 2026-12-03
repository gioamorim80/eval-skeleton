"""OpenRouter chat-completions provider over httpx.

Failures of a call come back as an error ``Response``; only a missing API key
at construction raises.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from eval_skeleton.modules.generation.core.models import (
    ErrorDetail,
    GenerationParams,
    ModelPrice,
    Response,
)
from eval_skeleton.shared.config import OPENROUTER_API_KEY, ConfigError, get_str, load_env
from eval_skeleton.shared.http import RetryExhaustedError, build_async_client, send_with_retry
from eval_skeleton.shared.logging import LogContext, chars, get_logger, log

__all__ = ["OpenRouterConfigError", "OpenRouterProvider"]

BASE_URL = "https://openrouter.ai/api/v1"
TIMEOUT_S = 60.0

_logger = get_logger("generation")


class OpenRouterConfigError(RuntimeError):
    """Raised when ``OPENROUTER_API_KEY`` is absent. The message names the variable only."""


class OpenRouterProvider:
    """A ``ModelProvider`` that calls OpenRouter's OpenAI-compatible API."""

    def __init__(
        self,
        api_key: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Store the key (read through ``shared.config`` when not given) and the HTTP client.

        Raises ``OpenRouterConfigError`` naming ``OPENROUTER_API_KEY`` when no key is available.
        """
        if api_key is None:
            load_env()
            try:
                api_key = get_str(OPENROUTER_API_KEY, required=True)
            except ConfigError:
                raise OpenRouterConfigError(
                    f"Missing required environment variable {OPENROUTER_API_KEY}"
                ) from None
        if not api_key:
            raise OpenRouterConfigError(
                f"Missing required environment variable {OPENROUTER_API_KEY}"
            )
        self._api_key = api_key
        self._client = http_client
        self._prices: dict[str, ModelPrice] | None = None

    def _get_client(self) -> httpx.AsyncClient:
        """Return the injected client, or build one lazily with the 60 s timeout."""
        if self._client is None:
            self._client = build_async_client(TIMEOUT_S)
        return self._client

    def _headers(self) -> dict[str, str]:
        """Return the request headers; the key is only ever placed here."""
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    @staticmethod
    def _error(
        kind: str,
        message: str,
        latency_s: float,
        response_id: str,
        status_code: int | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        reported_cost_usd: float | None = None,
    ) -> Response:
        """Build an error Response (no text, no returned model id).

        Tokens and cost are zero unless the provider billed for the call, as with a 200 reply
        whose content could not be used.
        """
        return Response(
            response_id=response_id,
            text="",
            model_id_returned=None,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reported_cost_usd=reported_cost_usd,
            latency_s=latency_s,
            error=ErrorDetail(kind=kind, message=message, status_code=status_code),
        )

    async def complete(
        self,
        model_id: str,
        messages: list[dict[str, str]],
        params: GenerationParams,
        sample_index: int,
        log_ctx: LogContext | None = None,
    ) -> Response:
        """Call the chat completions endpoint and return a Response; never raises.

        ``sample_index`` is not sent: it only distinguishes cache entries, and
        the sampling itself comes from the temperature.
        """
        # generate() rebinds the id to the call's own; the context's id is the best value here.
        response_id = (log_ctx.response_id if log_ctx else None) or ""
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": messages,
            "temperature": params.temperature,
            "max_tokens": params.max_tokens,
        }
        # Omitted when unset so the provider default applies and unset requests stay unchanged.
        if params.reasoning_effort is not None:
            payload["reasoning"] = {"effort": params.reasoning_effort}
        start = time.perf_counter()
        try:
            client = self._get_client()
            request = client.build_request(
                "POST",
                f"{BASE_URL}/chat/completions",
                json=payload,
                headers=self._headers(),
                timeout=TIMEOUT_S,
            )
            result = await send_with_retry(client, request, log_ctx=log_ctx)
        except httpx.HTTPError as exc:
            # Non-timeout transport errors (connection reset, DNS) are not retried by send_with_retry.
            latency = time.perf_counter() - start
            log(_logger, logging.WARNING, f"transport error {type(exc).__name__}", log_ctx)
            return self._error("transport", type(exc).__name__, latency, response_id)
        latency = time.perf_counter() - start

        if isinstance(result, RetryExhaustedError):
            kind = "timeout" if result.timed_out else "http_status"
            message = (
                f"timed out after {result.attempts} attempts"
                if result.timed_out
                else f"HTTP {result.status_code} after {result.attempts} attempts"
            )
            log(_logger, logging.WARNING, f"call failed kind={kind}", log_ctx)
            return self._error(kind, message, latency, response_id, result.status_code)

        if result.status_code >= 400:
            log(_logger, logging.WARNING, f"call failed status={result.status_code}", log_ctx)
            return self._error(
                "http_status",
                f"HTTP {result.status_code}: {chars(result.text)}",
                latency,
                response_id,
                result.status_code,
            )

        try:
            body: Any = result.json()
        except ValueError:
            body = None
        try:
            return self._parse(body, latency, response_id)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            log(_logger, logging.WARNING, f"malformed response body {type(exc).__name__}", log_ctx)
            # The provider already billed for this call, so the spend must still be counted.
            prompt_tokens, completion_tokens, cost = self._usage(body)
            return self._error(
                "malformed_response",
                f"{type(exc).__name__}: {exc} (finish_reason={self._finish_reason(body)})",
                latency,
                response_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                reported_cost_usd=cost,
            )

    @staticmethod
    def _usage(body: Any) -> tuple[int, int, float | None]:
        """Return (prompt tokens, completion tokens, cost) from a body's usage block.

        Never raises: a missing or unreadable usage block gives zeros and no cost.
        """
        try:
            usage = body.get("usage") or {}
            cost = usage.get("cost")
            return (
                int(usage.get("prompt_tokens") or 0),
                int(usage.get("completion_tokens") or 0),
                float(cost) if cost is not None else None,
            )
        except (ValueError, TypeError, AttributeError):
            return 0, 0, None

    @staticmethod
    def _finish_reason(body: Any) -> str:
        """Return the first choice's finish_reason, or "unknown" when the body has none."""
        try:
            reason = body["choices"][0]["finish_reason"]
        except (KeyError, IndexError, TypeError):
            return "unknown"
        return str(reason) if reason is not None else "unknown"

    @staticmethod
    def _parse(body: Any, latency_s: float, response_id: str) -> Response:
        """Map a completion body to a Response; raises ValueError/KeyError/TypeError if malformed."""
        text = body["choices"][0]["message"]["content"]
        if not isinstance(text, str):
            raise TypeError("message content is not a string")
        returned_model = body["model"]
        if not isinstance(returned_model, str):
            raise TypeError("model is not a string")
        usage = body.get("usage") or {}
        cost = usage.get("cost")
        return Response(
            response_id=response_id,
            text=text,
            model_id_returned=returned_model,
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            reported_cost_usd=float(cost) if cost is not None else None,
            latency_s=latency_s,
        )

    async def price_list(self) -> dict[str, ModelPrice]:
        """Return per-token prices by model id from ``GET /models``, memoized in memory.

        On failure returns an empty table without memoizing it, so a later call retries.
        """
        if self._prices is not None:
            return self._prices
        try:
            client = self._get_client()
            request = client.build_request(
                "GET", f"{BASE_URL}/models", headers=self._headers(), timeout=TIMEOUT_S
            )
            result = await send_with_retry(client, request)
        except httpx.HTTPError:
            _logger.warning("price list request failed")
            return {}
        if isinstance(result, RetryExhaustedError) or result.status_code >= 400:
            _logger.warning("price list request failed")
            return {}
        try:
            data = result.json()["data"]
            prices: dict[str, ModelPrice] = {}
            for entry in data:
                try:
                    pricing = entry["pricing"]
                    prices[entry["id"]] = ModelPrice(
                        prompt_usd_per_token=float(pricing["prompt"]),
                        completion_usd_per_token=float(pricing["completion"]),
                    )
                except (KeyError, TypeError, ValueError):
                    continue  # a model with no usable price is simply absent
        except (ValueError, KeyError, TypeError):
            _logger.warning("price list body malformed")
            return {}
        self._prices = prices
        return prices
