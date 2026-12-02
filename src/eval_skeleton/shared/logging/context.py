"""Immutable log context and the single logging helper (standard library only)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass


def get_logger(module_name: str) -> logging.Logger:
    """Return the logger named ``eval_skeleton.<module_name>``."""
    return logging.getLogger(f"eval_skeleton.{module_name}")


@dataclass(frozen=True, slots=True)
class LogContext:
    """Immutable logging context: the run id and, for one call, its Response_ID.

    Holds no candidate value. It is passed along with each call, never kept in
    shared state, so concurrent calls cannot overwrite each other's ids.
    """

    run_id: str | None = None
    response_id: str | None = None

    @classmethod
    def for_run(cls, run_id: str) -> LogContext:
        """Return a run-level context that carries only the run id."""
        return cls(run_id=run_id)

    def for_call(self, *, response_id: str) -> LogContext:
        """Return a new context with this run id and the given response id; self is unchanged."""
        return LogContext(run_id=self.run_id, response_id=response_id)

    def extra(self) -> dict[str, str]:
        """Return the logging ``extra`` dict with only the non-None keys of run_id and response_id."""
        out: dict[str, str] = {}
        if self.run_id is not None:
            out["run_id"] = self.run_id
        if self.response_id is not None:
            out["response_id"] = self.response_id
        return out


def log(
    logger: logging.Logger,
    level: int,
    msg: str,
    ctx: LogContext | None = None,
    *,
    fields: Mapping[str, str | int] | None = None,
) -> None:
    """Log ``msg`` with the context ids (and optional ``fields``) passed through ``extra``.

    ``fields`` is an opaque mapping meant for generation and runs (the
    Mapping_Line). The context ids win over a same-named field, so a caller
    cannot overwrite them.
    """
    extra: dict[str, str | int] = {}
    if fields:
        extra.update(fields)
    if ctx is not None:
        extra.update(ctx.extra())
    logger.log(level, msg, extra=extra)


def chars(text: str) -> str:
    """Return ``"<n> chars"``; the only way a prompt, response or raw judge output enters a log line."""
    return f"{len(text)} chars"
