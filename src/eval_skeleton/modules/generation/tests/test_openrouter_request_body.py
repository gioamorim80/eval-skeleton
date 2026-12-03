"""The OpenRouter request body carries `reasoning` only when an effort is set."""

import asyncio
import json
from typing import get_args

import httpx
import pytest

from eval_skeleton.modules.generation import GenerationParams, OpenRouterProvider, ReasoningEffort

MESSAGES = [{"role": "user", "content": "hi"}]
OK_BODY = {
    "model": "acme/m",
    "choices": [{"finish_reason": "stop", "message": {"content": "hello"}}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
}


def _sent_body(params: GenerationParams) -> dict:
    """Send one call through a MockTransport and return the JSON body it received."""
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json=OK_BODY)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenRouterProvider(api_key="test-key", http_client=client)
    response = asyncio.run(provider.complete("acme/m", MESSAGES, params, 0))
    assert response.error is None
    assert len(captured) == 1
    return captured[0]


@pytest.mark.parametrize("effort", get_args(ReasoningEffort))
def test_set_effort_is_sent_as_reasoning_effort(effort):
    body = _sent_body(GenerationParams(reasoning_effort=effort))
    assert body["reasoning"] == {"effort": effort}


def test_unset_effort_sends_no_reasoning_key():
    body = _sent_body(GenerationParams())
    assert "reasoning" not in body
    assert set(body) == {"model", "messages", "temperature", "max_tokens"}


def test_set_effort_leaves_other_fields_unchanged():
    base = _sent_body(GenerationParams(temperature=0.3, max_tokens=99))
    with_effort = _sent_body(
        GenerationParams(temperature=0.3, max_tokens=99, reasoning_effort="low")
    )
    del with_effort["reasoning"]
    assert with_effort == base
