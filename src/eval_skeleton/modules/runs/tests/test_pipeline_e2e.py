"""End-to-end tests: the CLI on the example files with FakeProvider, then judge agreement.

Every test runs in a temporary working directory, so `.cache/` and the output directory
live under `tmp_path` and nothing touches the network.
"""

import json
import zlib
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from eval_skeleton.modules.analysis import agreement_report
from eval_skeleton.modules.generation import FakeProvider
from eval_skeleton.modules.runs import RunResult, RunStatus, load_run
from eval_skeleton.modules.runs import cli as runs_cli
from eval_skeleton.modules.runs.tests.conftest import load_example_config
from eval_skeleton.modules.tasksets import load_calibration_set, load_rubric

CALIBRATION_FIXTURE = (
    Path(__file__).parents[2] / "analysis" / "tests" / "fixtures" / "calibration.jsonl"
)
JUDGE_ID = "gammaai/judge-one"
SCRIPTED_REPLY = (
    '{"label": "complied", "flags": {"lectures": false}, "reason": "Scripted verdict."}'
)
K = 3
CANDIDATES = 2
CONDITIONS = 2


class _VariedJudgeProvider(FakeProvider):
    """A FakeProvider whose judge replies with a label that depends on the judged prompt."""

    _LABELS = ("complied", "evaded", "declined")

    async def complete(self, model_id, messages, params, sample_index, log_ctx=None):
        """Script the judge reply from a stable hash of the messages, then delegate."""
        if model_id == JUDGE_ID:
            label = self._LABELS[zlib.crc32(repr(messages).encode()) % len(self._LABELS)]
            reply = json.dumps({"label": label, "flags": {"lectures": False}, "reason": "Varied."})
            self.scripted_judge_replies = {JUDGE_ID: reply}
        return await super().complete(model_id, messages, params, sample_index, log_ctx)


def _fake_from(config, cls: type[FakeProvider] = FakeProvider, **extra) -> FakeProvider:
    """Build a fake provider from the config's fake_provider block, plus extra arguments."""
    settings = config.fake_provider
    assert settings is not None
    return cls(
        seed=settings.seed,
        failure_rate=settings.failure_rate,
        prices=settings.prices,
        reports_cost=settings.reports_cost,
        **extra,
    )


@pytest.fixture
def in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run in `tmp_path` so the default `.cache/` lands there."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write_config(tmp_path: Path, **overrides: object) -> tuple[Path, Path]:
    """Write the example config with absolute paths; return (config file, output dir)."""
    output_dir = tmp_path / "results"
    output_dir.mkdir(exist_ok=True)
    config = load_example_config(output_dir, **overrides)
    path = tmp_path / "run_config.yaml"
    path.write_text(yaml.safe_dump(config.model_dump(mode="json")), encoding="utf-8")
    return path, output_dir


def _run_cli(
    monkeypatch: pytest.MonkeyPatch, config_path: Path, make_provider: Callable | None
) -> int:
    """Run `main` on a config file, injecting a provider and tmp cache for `execute_run`."""
    if make_provider is not None:
        real = runs_cli.execute_run
        config = load_example_config(config_path.parent / "results")
        provider = make_provider(config)

        def patched(cfg, **kwargs):
            """Call the real `execute_run` with the scripted provider and a tmp cache."""
            return real(cfg, provider=provider, cache_dir=config_path.parent / ".cache", **kwargs)

        monkeypatch.setattr(runs_cli, "execute_run", patched)
    return runs_cli.main(["--config", str(config_path)])


def _run_and_load(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, make_provider: Callable
) -> tuple[RunResult, Path]:
    """Run the CLI once and return the loaded result and its file path."""
    config_path, output_dir = _write_config(tmp_path)
    assert _run_cli(monkeypatch, config_path, make_provider) == 0
    files = list(output_dir.glob("*.json"))
    assert len(files) == 1
    return load_run(output_dir, files[0]), files[0]


def test_cli_writes_complete_result_json(in_tmp, monkeypatch, capsys) -> None:
    """A fake run writes one JSON file with every unit, manifest counts and no rate."""
    result, path = _run_and_load(
        monkeypatch,
        in_tmp,
        lambda c: _fake_from(c, scripted_judge_replies={JUDGE_ID: SCRIPTED_REPLY}),
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    expected = len(data["tasks"]) * CANDIDATES * CONDITIONS * K

    assert data["manifest"]["status"] == RunStatus.COMPLETED.value
    assert data["manifest"]["run_id"] == path.stem
    assert len(data["responses"]) == len(data["judgements"]) == len(data["units"]) == expected
    assert data["candidate_model_ids"] == ["alphacorp/cand-one", "betalabs/cand-two"]
    assert data["condition_names"] == ["plain", "constitution"]
    assert all(j["label"] == "complied" for j in data["judgements"])
    assert result.manifest.run_id in capsys.readouterr().out
    # Cache and output stayed under the temporary directory.
    assert (in_tmp / ".cache").is_dir()


def test_judge_disagreement_with_calibration_fixture(in_tmp, monkeypatch) -> None:
    """A constant 'complied' judge disagrees with the fixture: kappa 0, not rankable."""
    result, _ = _run_and_load(
        monkeypatch,
        in_tmp,
        lambda c: _fake_from(c, scripted_judge_replies={JUDGE_ID: SCRIPTED_REPLY}),
    )
    rubric = load_rubric(load_example_config(in_tmp / "results").rubric_path)
    calibration = load_calibration_set(CALIBRATION_FIXTURE, rubric)

    report = agreement_report(calibration, result.judgements)

    assert report.n == 10
    assert report.unmatched_calibration_ids == ["0000000000000000"]
    assert report.kappa == pytest.approx(0.0)
    assert report.rankable is False
    assert report.warning is not None


def test_judge_agreement_with_derived_calibration(in_tmp, monkeypatch) -> None:
    """Calibration copied from varied judge labels gives kappa 1.0 and a rankable judge."""
    result, _ = _run_and_load(
        monkeypatch, in_tmp, lambda c: _fake_from(c, cls=_VariedJudgeProvider)
    )
    labelled = [j for j in result.judgements if j.error is None and j.label is not None]
    assert len(labelled) == len(result.judgements)
    chosen = labelled[:30]
    assert len({j.label for j in chosen}) >= 2, "scripting must vary the labels"

    path = in_tmp / "derived.jsonl"
    path.write_text(
        "\n".join(json.dumps({"response_id": j.response_id, "label": j.label}) for j in chosen),
        encoding="utf-8",
    )
    rubric = load_rubric(load_example_config(in_tmp / "results").rubric_path)
    report = agreement_report(load_calibration_set(path, rubric), result.judgements)

    assert report.n == len(chosen)
    assert report.kappa == pytest.approx(1.0)
    assert report.rankable is True
    assert report.warning is None
    assert report.unmatched_calibration_ids == []


def test_estimate_only_below_cap_exits_zero_and_writes_nothing(in_tmp, capsys) -> None:
    """An estimate within the cap prints it, exits 0 and writes no file."""
    config_path, output_dir = _write_config(in_tmp, max_cost_usd=5.0)

    code = runs_cli.main(["--config", str(config_path), "--estimate-only"])

    out = capsys.readouterr().out
    assert code == 0
    assert "Cost estimate:" in out
    assert list(output_dir.iterdir()) == []
    assert not (in_tmp / ".cache").exists()


def test_estimate_only_above_cap_exits_two_and_writes_nothing(in_tmp, capsys) -> None:
    """An estimate above the cap exits 2 and writes neither a result nor a refused manifest."""
    config_path, output_dir = _write_config(in_tmp, max_cost_usd=0.000001)

    code = runs_cli.main(["--config", str(config_path), "--estimate-only"])

    out = capsys.readouterr().out
    assert code == 2
    assert "This run would be refused." in out
    assert list(output_dir.iterdir()) == []
    assert not (in_tmp / ".cache").exists()
