"""Response ids and the character-based token estimate."""

import hashlib
import json
import math


def compute_response_id(
    task_id: str, candidate_model_id: str, condition_name: str, sample_index: int
) -> str:
    """Return the first 16 hex chars of SHA-256 over the compact JSON array of the four values.

    JSON encoding escapes delimiters, so moving a character between two fields
    always changes the id.
    """
    payload = json.dumps(
        [task_id, candidate_model_id, condition_name, sample_index],
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def token_estimate(messages: list[dict[str, str]]) -> int:
    """Return ceil(total characters of all message contents / 4). No tokenizer is used."""
    total = sum(len(message["content"]) for message in messages)
    return math.ceil(total / 4)
