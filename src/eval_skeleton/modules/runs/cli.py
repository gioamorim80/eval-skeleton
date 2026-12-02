"""Command-line interface: run or estimate an evaluation from a Run_Config file.

Run as `python -m eval_skeleton.modules.runs.cli --config <file>`. There is no
`[project.scripts]` entry (25.3). The CLI has no Scoring_Function and computes
no Rate, so the result file it writes holds no Rate and no Bootstrap_Interval (21.15).

Exit codes:
    0  run completed, or `--estimate-only` within the cap with no refusal condition
    1  invalid config, missing config file, or another non-refusal error
    2  refusal: `RunRefusedError`, or `--estimate-only` for a run that would be refused
    3  run ended with status `stopped_cost_cap`
    4  `OPENROUTER_API_KEY` missing while the config selects `openrouter`
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from eval_skeleton.modules.runs.core.models import (
    RunConfig,
    RunConfigError,
    RunRefusedError,
    RunStatus,
    load_run_config,
    validate_dry_run_count,
)
from eval_skeleton.modules.runs.core.pipeline import execute_run
from eval_skeleton.modules.runs.core.preflight import EstimateOutcome, estimate_run
from eval_skeleton.modules.runs.core.result_store import REFUSED_DIRNAME
from eval_skeleton.shared.config import OPENROUTER_API_KEY, get_str, load_env

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_REFUSED = 2
EXIT_COST_CAP = 3
EXIT_NO_KEY = 4


def _build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for the CLI."""
    parser = argparse.ArgumentParser(
        prog="python -m eval_skeleton.modules.runs.cli",
        description="Run or estimate an evaluation from a Run_Config file.",
    )
    parser.add_argument("--config", required=True, help="path to the Run_Config YAML file")
    parser.add_argument(
        "--dry-run",
        type=int,
        metavar="N",
        default=None,
        help="use only the first N tasks (overrides dry_run_task_count)",
    )
    parser.add_argument(
        "--estimate-only",
        action="store_true",
        help="print the cost estimate and the cap, make no call and write no file",
    )
    return parser


def _print_estimate(outcome: EstimateOutcome) -> None:
    """Print the Cost_Estimate with the per-model breakdown and the Cost_Cap."""
    estimate = outcome.estimate
    if estimate is not None:
        print(f"Cost estimate: ${estimate.total_usd:.6f}")
        for model_id, usd in sorted(estimate.by_model.items()):
            print(f"  {model_id}: ${usd:.6f}")
        print(f"Calls not cached: {estimate.calls_not_cached}")
    print(f"Cost cap: ${outcome.cap_usd:.6f}")


def _estimate_only(config: RunConfig) -> int:
    """Run the Estimate_Only_Check, print it and return the exit code (21.3, 21.10 to 21.12)."""
    outcome = estimate_run(config)
    _print_estimate(outcome)
    if outcome.would_be_refused:
        print(f"Refusal reason: {outcome.reason}")
        print("This run would be refused.")
        return EXIT_REFUSED
    return EXIT_OK


def _real_run(config: RunConfig) -> int:
    """Execute the run, print the outcome and return the exit code (21.1, 21.4, 21.6, 21.8)."""
    try:
        result = execute_run(config)
    except RunRefusedError as exc:
        print(f"Run refused: {exc.reason}")
        if exc.run_id is not None:
            manifest_path = Path(config.output_dir) / REFUSED_DIRNAME / f"{exc.run_id}.json"
            # The write can fail inside execute_run, so only name a file that exists.
            if manifest_path.is_file():
                print(f"Refused manifest: {manifest_path}")
        return EXIT_REFUSED
    manifest = result.manifest
    result_path = Path(config.output_dir) / f"{manifest.run_id}.json"
    print(f"Run id: {manifest.run_id}")
    print(f"Status: {manifest.status.value}")
    print(f"Total cost: ${manifest.total_cost_usd:.6f}")
    print(
        f"Errors: {manifest.error_response_count} response, "
        f"{manifest.error_judgement_count} judgement"
    )
    print(f"Result file: {result_path}")
    return EXIT_COST_CAP if manifest.status is RunStatus.STOPPED_COST_CAP else EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments, run or estimate, and return the process exit code."""
    try:
        args = _build_parser().parse_args(argv)
    except SystemExit as exc:
        # argparse exits with 2 on a usage error, which would read as a refusal.
        return EXIT_OK if exc.code in (0, None) else EXIT_ERROR
    load_env()
    try:
        config = load_run_config(args.config)
        if args.dry_run is not None:
            config = config.model_copy(
                update={"dry_run_task_count": validate_dry_run_count(args.dry_run)}
            )
    except RunConfigError as exc:
        print(f"Invalid run config: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if config.provider == "openrouter" and get_str(OPENROUTER_API_KEY) is None:
        print(f"Missing required environment variable {OPENROUTER_API_KEY}", file=sys.stderr)
        return EXIT_NO_KEY
    try:
        return _estimate_only(config) if args.estimate_only else _real_run(config)
    except Exception as exc:  # noqa: BLE001 - last-resort boundary: report and exit 1
        print(f"Error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
