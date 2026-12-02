"""Environment-only configuration: typed getters over ``os.environ`` and ``.env``.

Technical capability only. Values never appear in error messages or logs.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

__all__ = [
    "APP_LIVE_RUNS_ENABLED",
    "APP_LIVE_RUN_MAX_PROMPTS",
    "DEFAULT_LIVE_RUNS_ENABLED",
    "DEFAULT_LIVE_RUN_MAX_PROMPTS",
    "OPENROUTER_API_KEY",
    "ConfigError",
    "get_bool",
    "get_int",
    "get_str",
    "load_env",
]

OPENROUTER_API_KEY = "OPENROUTER_API_KEY"
APP_LIVE_RUNS_ENABLED = "APP_LIVE_RUNS_ENABLED"
APP_LIVE_RUN_MAX_PROMPTS = "APP_LIVE_RUN_MAX_PROMPTS"

DEFAULT_LIVE_RUNS_ENABLED = False
DEFAULT_LIVE_RUN_MAX_PROMPTS = 5

_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})


class ConfigError(ValueError):
    """Raised when a configuration variable is missing or malformed.

    The message names the variable and never contains its value.
    """


def load_env(path: str | Path = ".env") -> bool:
    """Load ``path`` into the environment when the file exists.

    Variables already set in the environment win over the file, so Streamlit
    secrets and CI settings are never overridden. Returns True if a file was loaded.
    """
    env_file = Path(path)
    if not env_file.is_file():
        return False
    return load_dotenv(env_file, override=False)


def get_str(name: str, default: str | None = None, *, required: bool = False) -> str | None:
    """Return the variable ``name`` as a string.

    An unset or blank variable falls back to ``default``. With ``required=True``
    a missing value raises ``ConfigError`` naming the variable only.
    """
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        if required:
            raise ConfigError(f"Missing required environment variable {name}")
        return default
    return raw


def get_bool(name: str, default: bool = False, *, required: bool = False) -> bool:
    """Return the variable ``name`` as a bool (1/true/yes/on or 0/false/no/off).

    Raises ``ConfigError`` naming the variable, without its value, when the
    value is not one of those words or when it is required and missing.
    """
    raw = get_str(name, None, required=required)
    if raw is None:
        return default
    word = raw.strip().lower()
    if word in _TRUE:
        return True
    if word in _FALSE:
        return False
    raise ConfigError(f"Environment variable {name} is not a valid boolean")


def get_int(name: str, default: int = 0, *, required: bool = False) -> int:
    """Return the variable ``name`` as an int.

    Raises ``ConfigError`` naming the variable, without its value, when the
    value is not an integer or when it is required and missing.
    """
    raw = get_str(name, None, required=required)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        raise ConfigError(f"Environment variable {name} is not a valid integer") from None
