"""Result files: atomic writes, loading and listing (Requirement 20).

Writes stay inside the output directory and its `refused/` subfolder. Listing
reads only the top level, so a refused run is never shown by an app.
"""

import contextlib
import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, ValidationError

from eval_skeleton.modules.runs.core.models import (
    RefusedRunLoadError,
    RunManifest,
    RunNotFoundError,
    RunResult,
    RunStatus,
)
from eval_skeleton.shared.logging import get_logger

_logger = get_logger("runs")

REFUSED_DIRNAME = "refused"


class RunFileError(ValueError):
    """Raised when a result file is unreadable, not JSON or fails validation.

    The message names the file and the failing field (20.5).
    """


def _atomic_write(model: BaseModel, directory: Path, run_id: str) -> Path:
    """Write `model` as JSON to `<directory>/<run_id>.json` via temp file and rename (20.6)."""
    if not run_id or Path(run_id).name != run_id or run_id in {".", ".."}:
        raise ValueError(f"run_id: {run_id!r} is not a safe file name")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{run_id}.json"
    # The temp file lives in the target directory so os.replace stays on one filesystem.
    fd, tmp_name = tempfile.mkstemp(dir=directory, prefix=f".{run_id}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(model.model_dump_json(indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise
    return target


def write_result(result: RunResult, output_dir: str | Path) -> Path:
    """Write a Run_Result at the top level of `output_dir` and return its path (20.1)."""
    return _atomic_write(result, Path(output_dir), result.manifest.run_id)


def write_refused(manifest: RunManifest, output_dir: str | Path) -> Path:
    """Write a Refused_Manifest into `<output_dir>/refused/` and return its path (19.11)."""
    if manifest.status is not RunStatus.REFUSED:
        raise ValueError("status: write_refused needs a manifest with status 'refused'")
    return _atomic_write(manifest, Path(output_dir) / REFUSED_DIRNAME, manifest.run_id)


def _describe_validation_error(path: Path, exc: ValidationError) -> str:
    """Name the file and every failing field of a pydantic error."""
    parts = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err["loc"]) or "<root>"
        parts.append(f"{loc}: {err['msg']}")
    return f"{path}: invalid result file ({'; '.join(parts)})"


def _read_json(path: Path) -> object:
    """Read and parse a JSON file, raising `RunFileError` that names the file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RunFileError(f"{path}: cannot read file: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RunFileError(
            f"{path}: not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}"
        ) from exc


def _refusal_from_data(data: object) -> RunManifest | None:
    """Return the manifest when `data` is a valid refused manifest, else None."""
    if not isinstance(data, dict) or data.get("status") != RunStatus.REFUSED.value:
        return None
    try:
        return RunManifest.model_validate(data)
    except ValidationError:
        return None


def _parse_run_file(path: Path) -> RunResult:
    """Parse one file into a `RunResult`; raise `RefusedRunLoadError` for a refused manifest."""
    data = _read_json(path)
    refused = _refusal_from_data(data)
    if refused is not None:
        raise RefusedRunLoadError(refused.run_id, refused.reason)
    if isinstance(data, dict) and isinstance(data.get("manifest"), dict):
        manifest_status = data["manifest"].get("status")
        if manifest_status == RunStatus.REFUSED.value:
            # A Run_Result must never hold a refused manifest; treat it as a refusal.
            run_id = str(data["manifest"].get("run_id", path.stem))
            raise RefusedRunLoadError(run_id, data["manifest"].get("reason"))
    try:
        return RunResult.model_validate(data)
    except ValidationError as exc:
        raise RunFileError(_describe_validation_error(path, exc)) from exc


def load_run(output_dir: str | Path, run_id_or_path: str | Path) -> RunResult:
    """Load a Displayable_Run by file path or by run id (20.2).

    Raises `RefusedRunLoadError` for a refused run (by id or path, 20.8, 20.13),
    `RunNotFoundError` for an unknown id and `RunFileError` naming the file and
    field for invalid JSON or schema failures (20.5).
    """
    out = Path(output_dir)
    candidate = Path(run_id_or_path)
    looks_like_path = candidate.suffix == ".json" or len(candidate.parts) > 1
    if looks_like_path:
        if not candidate.is_file():
            raise RunFileError(f"{candidate}: file not found")
        return _parse_run_file(candidate)

    run_id = str(run_id_or_path)
    result_path = out / f"{run_id}.json"
    if result_path.is_file():
        return _parse_run_file(result_path)

    # Looked up solely to raise RefusedRunLoadError; never returned (20.13, 20.14).
    refused_path = out / REFUSED_DIRNAME / f"{run_id}.json"
    if refused_path.is_file():
        refused = _refusal_from_data(_read_json(refused_path))
        if refused is not None:
            raise RefusedRunLoadError(refused.run_id, refused.reason)
        raise RunFileError(f"{refused_path}: not a valid refused manifest")
    raise RunNotFoundError(run_id)


def list_runs(output_dir: str | Path) -> list[RunManifest]:
    """Return the manifests of Displayable_Runs at the top level of `output_dir`.

    Scans `*.json` at the top level only (20.10, 20.11). Unreadable or invalid
    files are skipped with a warning that names the file (20.12). Sorted by
    creation time, then run id.
    """
    out = Path(output_dir)
    if not out.is_dir():
        return []
    manifests: list[RunManifest] = []
    for path in sorted(out.glob("*.json")):
        if not path.is_file():
            continue
        try:
            result = _parse_run_file(path)
        except (RunFileError, RefusedRunLoadError) as exc:
            _logger.warning("skipping %s in run listing: %s", path, exc)
            continue
        if result.manifest.status in (RunStatus.COMPLETED, RunStatus.STOPPED_COST_CAP):
            manifests.append(result.manifest)
    manifests.sort(key=lambda m: (m.created_at_utc, m.run_id))
    return manifests
