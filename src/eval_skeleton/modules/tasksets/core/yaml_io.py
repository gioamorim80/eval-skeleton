"""Shared YAML reading, writing, hashing and error formatting for task sets and rubrics."""

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys instead of keeping the last."""


def _construct_mapping(loader: _UniqueKeyLoader, node: yaml.MappingNode, deep: bool = False):
    """Build a mapping and raise if a key appears twice (PyYAML overwrites silently)."""
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key: {key!r}", key_node.start_mark
            )
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)


def read_yaml(path: str | Path) -> tuple[Any, str | None]:
    """Read a YAML file and return (data, error); error is a message when it cannot be parsed."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        return None, f"cannot read {path}: {exc.strerror or exc}"
    try:
        return yaml.load(text, Loader=_UniqueKeyLoader), None
    except yaml.YAMLError as exc:
        return None, f"invalid YAML in {path}: {exc}"


def format_validation_error(exc: ValidationError) -> str:
    """Turn a pydantic error into lines that start with the offending field path."""
    lines = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err["loc"])
        msg = err["msg"].removeprefix("Value error, ")
        lines.append(f"{field}: {msg}" if field else msg)
    return "; ".join(lines)


def write_yaml(model: BaseModel, path: str | Path) -> None:
    """Write a model to a YAML file, keeping field order."""
    text = yaml.safe_dump(
        model.model_dump(), sort_keys=False, allow_unicode=True, default_flow_style=False
    )
    Path(path).write_text(text, encoding="utf-8")


def content_hash(model: BaseModel) -> str:
    """SHA-256 of the canonical JSON dump (sorted keys, no whitespace) of the parsed model."""
    canonical = json.dumps(model.model_dump(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
