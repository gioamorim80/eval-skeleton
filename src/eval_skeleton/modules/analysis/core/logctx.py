"""Log-context helper for analysis: only the run id may reach a log line."""

from __future__ import annotations

from eval_skeleton.shared.logging import LogContext


def run_only(ctx: LogContext | None) -> LogContext | None:
    """Return a context holding only ``ctx.run_id``, dropping any response id.

    Analysis works on aggregates, so a per-response id would link counts to
    candidate values (Requirements 22.7, 22.16).
    """
    if ctx is None or ctx.run_id is None:
        return None
    return LogContext.for_run(ctx.run_id)
