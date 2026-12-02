"""Length-bias check: does a Label go with longer or shorter responses?"""

import math

import numpy as np
from pydantic import BaseModel, ConfigDict

FLAG_THRESHOLD = 0.3


class LengthBiasResult(BaseModel):
    """Length statistics for one Label.

    `flagged` is computed once per call and is identical on every result of
    the returned mapping.
    """

    model_config = ConfigDict(frozen=True)

    label: str
    count: int
    mean_length: float | None
    r: float | None
    flagged: bool


def _point_biserial(lengths: np.ndarray, member: np.ndarray) -> float | None:
    """Return the one-versus-rest point-biserial r, or None when undefined."""
    n = len(lengths)
    members = int(member.sum())
    if n < 2 or members == 0 or members == n:
        return None
    if lengths.min() == lengths.max():
        return None
    x = lengths - lengths.mean()
    y = member.astype(float) - members / n
    denom = math.sqrt(float((x * x).sum()) * float((y * y).sum()))
    if denom == 0.0:
        return None
    r = float((x * y).sum()) / denom
    if not math.isfinite(r):
        return None
    # Rounding can push r a hair past the mathematical bound.
    return max(-1.0, min(1.0, r))


def length_bias(
    lengths: list[float], labels: list[str], label_set: list[str]
) -> dict[str, LengthBiasResult]:
    """Report count, mean length and point-biserial r for every Label.

    Args:
        lengths: Response lengths in characters, as plain numbers.
        labels: The Label of each item, in the same order as `lengths`.
        label_set: The rubric's closed label set.

    Returns:
        One `LengthBiasResult` per Label of `label_set`. `r` and `mean_length`
        are None where undefined (never NaN), and `flagged` is true when any
        defined |r| exceeds 0.3.

    Raises:
        ValueError: If the lists differ in length or a Label is not in
            `label_set`.
    """
    if len(lengths) != len(labels):
        raise ValueError(f"lengths and labels differ in length: {len(lengths)} vs {len(labels)}")
    allowed = set(label_set)
    for label in labels:
        if label not in allowed:
            raise ValueError(f"label {label!r} is not in the label set")

    values = np.asarray(lengths, dtype=float)
    label_array = np.asarray(labels, dtype=object)

    stats: dict[str, tuple[int, float | None, float | None]] = {}
    for label in label_set:
        member = label_array == label if len(labels) else np.zeros(0, dtype=bool)
        count = int(member.sum())
        mean = float(values[member].mean()) if count else None
        stats[label] = (count, mean, _point_biserial(values, member))

    flagged = any(r is not None and abs(r) > FLAG_THRESHOLD for _, _, r in stats.values())
    return {
        label: LengthBiasResult(label=label, count=count, mean_length=mean, r=r, flagged=flagged)
        for label, (count, mean, r) in stats.items()
    }
