"""Model family resolution and the judge-independence check.

These functions live in ``runs`` because they take Candidate_Model ids, which
``judging`` must not receive.
"""

from collections.abc import Iterable, Mapping


def _normalise(family: str) -> str:
    """Return a family string in the form used for comparison (trimmed, casefolded)."""
    return family.strip().casefold()


def resolve_family(model_id: str, overrides: Mapping[str, str] | None = None) -> str | None:
    """Return the resolved family of a model id, or None when there is none.

    A Family_Override for the model id wins. Otherwise the family is the part
    before the first slash. An id with no slash and no override has no family.
    The result is casefolded so callers can compare with plain equality.
    """
    if overrides and model_id in overrides:
        override = _normalise(overrides[model_id])
        if override:
            return override
    if "/" not in model_id:
        return None
    prefix = _normalise(model_id.split("/", 1)[0])
    return prefix or None


def families_conflict(
    judge_model_id: str,
    candidate_model_ids: Iterable[str],
    overrides: Mapping[str, str] | None = None,
) -> bool:
    """Return True when the judge shares a resolved family with any candidate.

    A model with no resolved family never conflicts; a missing family is
    refused separately by the preflight checks.
    """
    judge_family = resolve_family(judge_model_id, overrides)
    if judge_family is None:
        return False
    return any(resolve_family(c, overrides) == judge_family for c in candidate_model_ids)
