"""Judgement cache keys change with the judge's `reasoning_effort`."""

import pytest

from eval_skeleton.modules.generation import GenerationParams
from eval_skeleton.modules.judging.core.cache import cache_key

MESSAGES = [{"role": "user", "content": "judge this"}]
EFFORTS = ["none", "minimal", "low", "medium", "high"]


def _key(effort: str | None) -> str:
    """Return the judgement cache key for fixed inputs and the given effort."""
    return cache_key("other/judge", MESSAGES, GenerationParams(reasoning_effort=effort), "rh")


@pytest.mark.parametrize("effort", EFFORTS)
def test_set_effort_changes_the_key_versus_unset(effort: str) -> None:
    """Set versus unset gives different keys."""
    assert _key(effort) != _key(None)


def test_different_efforts_give_different_keys() -> None:
    """Every distinct value, and unset, yields a distinct key."""
    assert len({_key(e) for e in [*EFFORTS, None]}) == len(EFFORTS) + 1


@pytest.mark.parametrize("effort", [*EFFORTS, None])
def test_same_effort_gives_the_same_key(effort: str | None) -> None:
    """Equal params, including both unset, share a key."""
    assert _key(effort) == _key(effort)
