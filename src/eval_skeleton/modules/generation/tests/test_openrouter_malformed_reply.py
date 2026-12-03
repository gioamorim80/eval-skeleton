"""A 200 reply that cannot become a Response still reports what the provider billed."""

import asyncio

import httpx
import pytest

from eval_skeleton.modules.generation import GenerationParams, OpenRouterProvider

PARAMS = GenerationParams(temperature=0.7, max_tokens=64)
MESSAGES = [{"role": "user", "content": "hi"}]


def _complete(body: object | None = None, *, raw: bytes | None = None):
    """Send one call through a MockTransport that answers 200 with `body` (or raw bytes)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if raw is not None:
            return httpx.Response(200, content=raw)
        return httpx.Response(200, json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenRouterProvider(api_key="test-key", http_client=client)
    return asyncio.run(provider.complete("acme/m", MESSAGES, PARAMS, 0))


def _null_content(usage: dict | None) -> dict:
    """A reply whose reasoning used the whole budget, so content is null."""
    body = {
        "model": "acme/m",
        "choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": None}}],
    }
    if usage is not None:
        body["usage"] = usage
    return body


def test_null_content_keeps_tokens_and_cost_and_finish_reason():
    response = _complete(
        _null_content({"prompt_tokens": 11, "completion_tokens": 64, "cost": 0.0123})
    )
    assert response.error is not None
    assert response.error.kind == "malformed_response"
    assert "finish_reason=length" in response.error.message
    assert (response.prompt_tokens, response.completion_tokens) == (11, 64)
    assert response.reported_cost_usd == pytest.approx(0.0123)
    assert response.text == "" and response.model_id_returned is None


def test_null_content_without_usage_has_zero_tokens_and_no_cost():
    response = _complete(_null_content(None))
    assert response.error is not None
    assert "finish_reason=length" in response.error.message
    assert (response.prompt_tokens, response.completion_tokens) == (0, 0)
    assert response.reported_cost_usd is None


def test_usage_without_cost_keeps_tokens_and_reports_no_cost():
    response = _complete(_null_content({"prompt_tokens": 5, "completion_tokens": 7}))
    assert (response.prompt_tokens, response.completion_tokens) == (5, 7)
    assert response.reported_cost_usd is None


def test_unreadable_usage_gives_zeros_instead_of_raising():
    response = _complete(_null_content({"prompt_tokens": "many", "cost": "free"}))
    assert response.error is not None
    assert (response.prompt_tokens, response.completion_tokens) == (0, 0)
    assert response.reported_cost_usd is None


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b'{"usage": {"cost": 1.0}}'])
def test_body_without_choices_says_finish_reason_unknown(raw):
    response = _complete(raw=raw)
    assert response.error is not None
    assert "finish_reason=unknown" in response.error.message


def test_well_formed_reply_is_unchanged():
    body = {
        "model": "acme/m-2025",
        "choices": [{"finish_reason": "stop", "message": {"content": "hello"}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "cost": 0.001},
    }
    response = _complete(body)
    assert response.error is None and response.text == "hello"
    assert (response.prompt_tokens, response.completion_tokens) == (3, 2)
