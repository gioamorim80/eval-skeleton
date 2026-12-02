"""Spend from a 200 reply with unusable content counts toward the cost cap.

Replies come from httpx.MockTransport through the real OpenRouterProvider; no network.
"""

import asyncio

import httpx
import pytest
from conftest import load_example_config

from eval_skeleton.modules.generation import GenerationParams, ModelPrice, OpenRouterProvider
from eval_skeleton.modules.runs import execute_run
from eval_skeleton.modules.runs.core.concurrency import CallLimiter
from eval_skeleton.modules.runs.core.cost import SpendTracker

PRICE = ModelPrice(prompt_usd_per_token=1e-6, completion_usd_per_token=2e-6)
PARAMS = GenerationParams(temperature=0.7, max_tokens=64)
MESSAGES = [{"role": "user", "content": "hi"}]
CAND = "alphacorp/cand-one"
JUDGE = "gammaai/judge-one"
PER_CALL_COST = 0.25


def _null_reply(usage: dict | None) -> httpx.Response:
    """A 200 reply with null content, as when reasoning uses up max_tokens."""
    body = {
        "model": CAND,
        "choices": [{"finish_reason": "length", "message": {"content": None}}],
    }
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


def _provider(usage: dict | None) -> OpenRouterProvider:
    """A provider whose every completion is a null-content reply with `usage`."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":  # the price list
            data = [
                {"id": m, "pricing": {"prompt": "0.000001", "completion": "0.000002"}}
                for m in (CAND, JUDGE)
            ]
            return httpx.Response(200, json={"data": data})
        return _null_reply(usage)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenRouterProvider(api_key="test-key", http_client=client)


def _through_limiter(provider: OpenRouterProvider, tracker: SpendTracker):
    """Run one call the way the pipeline does, through the limiter that feeds the tracker."""
    limiter = CallLimiter(2, tracker)
    return asyncio.run(
        limiter.run(lambda: provider.complete(CAND, MESSAGES, PARAMS, 0), cached=False, price=PRICE)
    )


def test_error_response_spend_is_recorded_by_the_tracker():
    tracker = SpendTracker(10.0)
    result = _through_limiter(
        _provider({"prompt_tokens": 11, "completion_tokens": 64, "cost": 0.5}), tracker
    )
    assert result is not None and result.error is not None
    assert tracker.total_usd == pytest.approx(0.5)
    assert tracker.calls_cost_reported == 1


def test_error_response_without_cost_is_priced_from_its_tokens():
    tracker = SpendTracker(10.0)
    _through_limiter(_provider({"prompt_tokens": 100, "completion_tokens": 50}), tracker)
    assert tracker.total_usd == pytest.approx(100 * 1e-6 + 50 * 2e-6)
    assert tracker.calls_cost_price_list == 1


def test_reply_without_usage_adds_no_spend():
    tracker = SpendTracker(10.0)
    result = _through_limiter(_provider(None), tracker)
    assert result is not None and result.error is not None
    assert (result.prompt_tokens, result.completion_tokens) == (0, 0)
    assert tracker.total_usd == 0.0


def test_spend_of_an_error_response_can_reach_the_cap():
    tracker = SpendTracker(0.4)
    provider = _provider({"prompt_tokens": 1, "completion_tokens": 64, "cost": 0.5})
    _through_limiter(provider, tracker)
    # The cap is now reached, so the next paid call is not made.
    assert _through_limiter(provider, tracker) is None
    assert tracker.calls_not_made == 1


def _run(workspace, usage):
    """Run the example config (one candidate, one condition, k=1) against the mock provider."""
    config = load_example_config(
        workspace.output_dir,
        provider="openrouter",
        fake_provider=None,
        candidate_model_ids=[CAND],
        conditions=[{"name": "plain"}],
        k=1,
        max_cost_usd=100.0,
    )
    return execute_run(config, provider=_provider(usage), cache_dir=workspace.cache_dir)


def test_manifest_total_includes_error_response_spend(workspace):
    result = _run(workspace, {"prompt_tokens": 1, "completion_tokens": 64, "cost": PER_CALL_COST})
    manifest = result.manifest
    assert manifest.error_response_count == len(result.responses) > 0
    assert manifest.total_cost_usd == pytest.approx(PER_CALL_COST * len(result.responses))
    assert manifest.calls_cost_reported == len(result.responses)


def test_manifest_total_is_zero_when_error_replies_have_no_usage(workspace):
    result = _run(workspace, None)
    assert result.manifest.error_response_count == len(result.responses) > 0
    assert result.manifest.total_cost_usd == 0.0
