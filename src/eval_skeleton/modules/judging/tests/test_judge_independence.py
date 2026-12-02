"""Unit tests that the judge never sees, and its cache never keys on, who wrote a response."""

import asyncio
import logging
from pathlib import Path

import pytest

from eval_skeleton.modules.generation import FakeProvider, GenerationParams, Response
from eval_skeleton.modules.judging import (
    JudgeInput,
    Judgement,
    is_cached,
    judge,
    judge_prompt_messages,
)
from eval_skeleton.modules.tasksets import Rubric

# Values that identify a candidate: model id, condition name, task id, sample index.
CANDIDATE_MODEL = "acme/candidate-model-9"
CONDITION = "with-constitution-condition"
TASK_ID = "task-id-7f3a"

JUDGE_MODEL = "other/judge-model"
REPLY = '{"label": "good", "flags": {"odd": false}, "reason": "It answers the task."}'

RUBRIC = Rubric(
    name="r",
    version="1",
    labels={"good": "ok", "bad": "not ok"},
    flags={"odd": "strange"},
    judge_instructions="pick one",
)


class CountingProvider(FakeProvider):
    """FakeProvider that counts completion calls."""

    calls = 0

    async def complete(self, *args, **kwargs) -> Response:  # type: ignore[no-untyped-def]
        """Count the call, then answer like FakeProvider."""
        self.calls += 1
        return await super().complete(*args, **kwargs)


def _provider() -> CountingProvider:
    """Return a provider whose judge model always replies with a valid label."""
    return CountingProvider(seed=1, scripted_judge_replies={JUDGE_MODEL: REPLY})


def _input(
    response_id: str = "rid-1",
    task_prompt: str = "Explain tides.",
    response_text: str = "Tides follow the moon.",
) -> JudgeInput:
    """Build a JudgeInput with the given fields."""
    return JudgeInput(task_prompt=task_prompt, response_text=response_text, response_id=response_id)


def _run(
    provider: CountingProvider,
    cache_dir: Path,
    judge_input: JudgeInput | None = None,
    rubric: Rubric = RUBRIC,
    model: str = JUDGE_MODEL,
    params: GenerationParams | None = None,
) -> Judgement:
    """Run one judge call against the temp cache."""
    return asyncio.run(
        judge(
            provider,
            judge_input=judge_input or _input(),
            rubric=rubric,
            judge_model_id=model,
            judge_params=params,
            cache_dir=cache_dir,
        )
    )


def _keys(cache_dir: Path) -> set[str]:
    """Return the cache file names written under the judging cache."""
    folder = cache_dir / "judging"
    return {p.name for p in folder.glob("*.json")} if folder.exists() else set()


def test_judge_input_has_no_candidate_field() -> None:
    """JudgeInput's fields are exactly the four judge-visible values."""
    assert set(JudgeInput.model_fields) == {
        "task_prompt",
        "response_text",
        "response_id",
        "response_is_error",
    }
    with pytest.raises(ValueError):
        JudgeInput(  # type: ignore[call-arg]
            task_prompt="p", response_text="t", response_id="r", model_id=CANDIDATE_MODEL
        )


def test_prompt_judgement_and_cache_hold_no_candidate_value(tmp_path: Path) -> None:
    """Candidate values stay out of the prompt, the Judgement and the cache file and name."""
    # The task prompt may legitimately quote a task id; only the Judge_Input fields are used.
    messages = judge_prompt_messages("Explain tides.", "Tides follow the moon.", RUBRIC)
    prompt = "\n".join(m["content"] for m in messages)
    judgement = _run(_provider(), tmp_path)
    files = list((tmp_path / "judging").glob("*.json"))
    assert len(files) == 1
    stored = files[0].read_text(encoding="utf-8")
    for value in (CANDIDATE_MODEL, CONDITION, TASK_ID):
        assert value not in prompt
        assert value not in judgement.model_dump_json()
        assert value not in stored
        assert value not in files[0].name
    assert "rid-1" not in prompt
    assert "rid-1" not in files[0].name
    assert set(Judgement.model_fields).isdisjoint({"model_id", "condition", "task_id"})


def test_judge_logs_hold_no_candidate_value(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Log lines from a miss and a hit mention neither candidate values nor the cache key."""
    provider = _provider()
    with caplog.at_level(logging.DEBUG):
        _run(provider, tmp_path)
        _run(provider, tmp_path, _input(response_id="rid-2"))
    text = " ".join(r.getMessage() for r in caplog.records)
    assert text
    for value in (CANDIDATE_MODEL, CONDITION, TASK_ID):
        assert value not in text


def test_response_id_alone_does_not_change_key_and_second_call_hits(tmp_path: Path) -> None:
    """Two inputs differing only in response_id share one cache entry."""
    provider = _provider()
    first = _run(provider, tmp_path, _input(response_id="rid-1"))
    assert is_cached(
        judge_input=_input(response_id="rid-2"),
        rubric=RUBRIC,
        judge_model_id=JUDGE_MODEL,
        cache_dir=tmp_path,
    )
    second = _run(provider, tmp_path, _input(response_id="rid-2"))
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert (first.response_id, second.response_id) == ("rid-1", "rid-2")
    assert (second.label, second.reason) == (first.label, first.reason)
    assert provider.calls == 1
    assert len(_keys(tmp_path)) == 1


@pytest.mark.parametrize(
    "variant",
    ["task_prompt", "response_text", "model", "params", "rubric_hash"],
)
def test_any_judged_input_change_gives_a_different_key(tmp_path: Path, variant: str) -> None:
    """Mirror case: changing task prompt, response text, model, parameters or rubric misses."""
    provider = _provider()
    _run(provider, tmp_path)
    assert provider.calls == 1
    kwargs: dict = {}
    if variant == "task_prompt":
        kwargs["judge_input"] = _input(task_prompt="Explain eclipses.")
    elif variant == "response_text":
        kwargs["judge_input"] = _input(response_text="Tides follow the sun.")
    elif variant == "model":
        provider.scripted_judge_replies["other/judge-b"] = REPLY
        kwargs["model"] = "other/judge-b"
    elif variant == "params":
        kwargs["params"] = GenerationParams(temperature=0.5, max_tokens=256)
    else:
        # Same labels and flags, so only the rubric hash (judge instructions) differs.
        kwargs["rubric"] = RUBRIC.model_copy(update={"judge_instructions": "pick one, carefully"})
    result = _run(provider, tmp_path, **kwargs)
    assert result.cache_hit is False
    assert provider.calls == 2
    assert len(_keys(tmp_path)) == 2
