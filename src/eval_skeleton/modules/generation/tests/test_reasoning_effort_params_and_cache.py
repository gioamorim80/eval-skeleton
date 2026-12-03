"""GenerationParams validation and generation cache keys for `reasoning_effort`."""

import pytest
from pydantic import ValidationError

from eval_skeleton.modules.generation import GenerationParams
from eval_skeleton.modules.generation.core.cache import cache_key

MESSAGES = [{"role": "user", "content": "hi"}]
EFFORTS = ["none", "minimal", "low", "medium", "high"]


def _key(effort: str | None) -> str:
    """Return the generation cache key for fixed inputs and the given effort."""
    return cache_key("acme/m", MESSAGES, GenerationParams(reasoning_effort=effort), 0)


def test_unset_is_the_default() -> None:
    """Omitting the field leaves it unset."""
    assert GenerationParams().reasoning_effort is None


def test_unknown_value_is_rejected_naming_the_field() -> None:
    """An out-of-set string fails validation and the error names `reasoning_effort`."""
    with pytest.raises(ValidationError, match="reasoning_effort"):
        GenerationParams(reasoning_effort="bogus")  # type: ignore[arg-type]


@pytest.mark.parametrize("effort", EFFORTS)
def test_set_effort_changes_the_key_versus_unset(effort: str) -> None:
    """Set versus unset gives different keys."""
    assert _key(effort) != _key(None)


def test_different_efforts_give_different_keys() -> None:
    """Every pair of distinct values yields distinct keys."""
    keys = {_key(e) for e in [*EFFORTS, None]}
    assert len(keys) == len(EFFORTS) + 1


@pytest.mark.parametrize("effort", [*EFFORTS, None])
def test_same_effort_gives_the_same_key(effort: str | None) -> None:
    """Equal params, including both unset, share a key."""
    assert _key(effort) == _key(effort)
