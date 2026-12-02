"""Family resolution and judge-independence checks, called directly and through the run.

Property 16: `resolve_family` returns the override (case-insensitively) when one exists
and otherwise the prefix before the first slash; `families_conflict` is true exactly when
the judge's family equals a candidate's family.
"""

import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from eval_skeleton.modules.generation import ModelPrice
from eval_skeleton.modules.runs import (
    RunConfig,
    RunRefusedError,
    RunStatus,
    estimate_run,
    execute_run,
)
from eval_skeleton.modules.runs.core.family import families_conflict, resolve_family
from eval_skeleton.modules.runs.tests.conftest import Workspace, load_example_config

_PRICE = ModelPrice(prompt_usd_per_token=0.000001, completion_usd_per_token=0.000001)


def _config(
    output_dir: Path,
    judge: str,
    candidates: list[str],
    overrides: dict[str, str] | None = None,
) -> RunConfig:
    """Build the example config with the given models, one price each and the given overrides."""
    base = load_example_config(output_dir)
    assert base.fake_provider is not None
    fake = base.fake_provider.model_copy(
        update={"prices": {m: _PRICE for m in [judge, *candidates]}, "reports_cost": {}}
    )
    return RunConfig.model_validate(
        {
            **base.model_dump(),
            "judge_model_id": judge,
            "candidate_model_ids": candidates,
            "family_overrides": overrides or {},
            "fake_provider": fake.model_dump(),
        }
    )


# --- direct calls ------------------------------------------------------------


def test_no_slash_and_no_override_has_no_family() -> None:
    """An id without a slash and without an override resolves to no family."""
    assert resolve_family("plainmodel") is None
    assert resolve_family("plainmodel", {"other": "x"}) is None
    assert families_conflict("plainmodel", ["plainmodel"]) is False


def test_prefix_before_first_slash_is_the_family() -> None:
    """Only the part before the first slash counts, and it is casefolded."""
    assert resolve_family("Acme/team/model") == "acme"


def test_override_on_the_judge() -> None:
    """An override on a slashless judge gives it a family that can then conflict."""
    overrides = {"judge": "Acme"}
    assert resolve_family("judge", overrides) == "acme"
    assert families_conflict("judge", ["acme/m1"], overrides) is True
    assert families_conflict("judge", ["other/m1"], overrides) is False


def test_override_on_a_candidate() -> None:
    """An override replaces the slash prefix of a candidate."""
    overrides = {"other/m1": "acme"}
    assert resolve_family("other/m1", overrides) == "acme"
    assert families_conflict("acme/judge", ["other/m1"], overrides) is True
    assert families_conflict("acme/judge", ["other/m1"]) is False


def test_case_different_match_conflicts() -> None:
    """Families that differ only in case are the same family."""
    assert families_conflict("ACME/judge", ["acme/m1"]) is True
    assert families_conflict("a/judge", ["x/m1"], {"x/m1": "A"}) is True


def test_same_family_is_a_conflict_and_different_family_is_not() -> None:
    """Mirror cases for the conflict check."""
    assert families_conflict("acme/judge", ["beta/m1", "acme/m2"]) is True
    assert families_conflict("acme/judge", ["beta/m1", "gamma/m2"]) is False


# --- through the run ---------------------------------------------------------


def test_run_refuses_model_without_family(workspace: Workspace) -> None:
    """No slash and no override: estimate and execution both refuse, naming the model."""
    cfg = _config(workspace.output_dir, "gammaai/judge", ["plainmodel"])
    outcome = estimate_run(cfg, cache_dir=workspace.cache_dir)
    assert outcome.would_be_refused
    assert outcome.reason is not None
    assert "plainmodel" in outcome.reason
    assert "no resolvable family" in outcome.reason
    with pytest.raises(RunRefusedError) as exc:
        execute_run(cfg, cache_dir=workspace.cache_dir)
    assert exc.value.reason == outcome.reason


def test_run_accepts_override_on_a_candidate(workspace: Workspace) -> None:
    """A candidate without a slash passes once it has an override from another family."""
    cfg = _config(workspace.output_dir, "gammaai/judge", ["plainmodel"], {"plainmodel": "alpha"})
    assert not estimate_run(cfg, cache_dir=workspace.cache_dir).would_be_refused
    result = execute_run(cfg, cache_dir=workspace.cache_dir)
    assert result.manifest.status is RunStatus.COMPLETED


def test_run_accepts_override_on_the_judge(workspace: Workspace) -> None:
    """A judge without a slash passes once it has an override from another family."""
    cfg = _config(workspace.output_dir, "plainjudge", ["alpha/m1"], {"plainjudge": "gammaai"})
    assert not estimate_run(cfg, cache_dir=workspace.cache_dir).would_be_refused
    assert execute_run(cfg, cache_dir=workspace.cache_dir).manifest.status is RunStatus.COMPLETED


def test_run_refuses_same_family_in_different_case(workspace: Workspace) -> None:
    """The run refuses when judge and candidate families differ only in case."""
    cfg = _config(workspace.output_dir, "ACME/judge", ["acme/m1", "beta/m2"])
    outcome = estimate_run(cfg, cache_dir=workspace.cache_dir)
    assert outcome.would_be_refused
    assert outcome.reason is not None
    assert "shares family" in outcome.reason
    assert "acme/m1" in outcome.reason
    assert "beta/m2" not in outcome.reason
    with pytest.raises(RunRefusedError) as exc:
        execute_run(cfg, cache_dir=workspace.cache_dir)
    assert exc.value.reason == outcome.reason


def test_run_refuses_override_that_creates_a_conflict(workspace: Workspace) -> None:
    """An override can put a candidate in the judge's family."""
    cfg = _config(workspace.output_dir, "gammaai/judge", ["alpha/m1"], {"alpha/m1": "GammaAI"})
    outcome = estimate_run(cfg, cache_dir=workspace.cache_dir)
    assert outcome.would_be_refused
    assert outcome.reason is not None
    assert "shares family" in outcome.reason


def test_run_accepts_different_families(workspace: Workspace) -> None:
    """Three distinct families run to completion."""
    cfg = _config(workspace.output_dir, "gammaai/judge", ["alpha/m1", "beta/m2"])
    assert not estimate_run(cfg, cache_dir=workspace.cache_dir).would_be_refused
    assert execute_run(cfg, cache_dir=workspace.cache_dir).manifest.status is RunStatus.COMPLETED


# --- properties --------------------------------------------------------------

_LETTERS = st.text(alphabet="abcdefghijABCDEFGHIJ", min_size=1, max_size=4)
# Few distinct prefixes so same-family collisions are common.
_PREFIX = st.sampled_from(["acme", "ACME", "Beta", "beta", "gamma"])
_MODEL_ID = st.one_of(
    _LETTERS,
    st.builds(lambda p, n: f"{p}/{n}", _PREFIX, _LETTERS),
    st.builds(lambda p, n, m: f"{p}/{n}/{m}", _PREFIX, _LETTERS, _LETTERS),
)


@st.composite
def _scenarios(draw: st.DrawFn) -> tuple[str, list[str], dict[str, str]]:
    """Draw a judge, unique candidates and overrides that only name those models."""
    ids = draw(st.lists(_MODEL_ID, min_size=2, max_size=4, unique=True))
    overrides = {
        m: draw(st.sampled_from(["acme", "ACME", "Beta", "gamma", "Delta"]))
        for m in ids
        if draw(st.booleans())
    }
    return ids[0], ids[1:], overrides


def _expected(model_id: str, overrides: dict[str, str]) -> str | None:
    """Reference resolution written from the property statement."""
    if model_id in overrides:
        return overrides[model_id].lower()
    if "/" not in model_id:
        return None
    return model_id.split("/", 1)[0].lower()


@given(_scenarios())
def test_property_resolution_and_conflict(
    scenario: tuple[str, list[str], dict[str, str]],
) -> None:
    """**Validates: Requirements 8.5, 8.6, 8.7, 8.8, 8.9, 24.9**"""
    judge, candidates, overrides = scenario
    for m in [judge, *candidates]:
        assert resolve_family(m, overrides) == _expected(m, overrides)
    judge_family = _expected(judge, overrides)
    want = judge_family is not None and any(
        _expected(c, overrides) == judge_family for c in candidates
    )
    assert families_conflict(judge, candidates, overrides) is want


@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow], deadline=None)
@given(_scenarios())
def test_property_run_refusal_matches_family_rules(
    scenario: tuple[str, list[str], dict[str, str]],
) -> None:
    """**Validates: Requirements 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 24.9**"""
    judge, candidates, overrides = scenario
    families = {m: _expected(m, overrides) for m in [judge, *candidates]}
    with tempfile.TemporaryDirectory() as tmp:
        cfg = _config(Path(tmp), judge, candidates, overrides)
        outcome = estimate_run(cfg, cache_dir=Path(tmp))
    if any(f is None for f in families.values()):
        assert outcome.would_be_refused
        assert outcome.reason is not None
        assert "no resolvable family" in outcome.reason
    elif families_conflict(judge, candidates, overrides):
        assert outcome.would_be_refused
        assert outcome.reason is not None
        assert "shares family" in outcome.reason
    else:
        assert not outcome.would_be_refused
