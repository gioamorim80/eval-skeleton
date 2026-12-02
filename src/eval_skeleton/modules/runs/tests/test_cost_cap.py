"""Property tests for the cost estimate, the Cost_Cap and the status rule.

Covers Properties 40 to 43 (Requirements 16.7, 16.8, 16.9, 16.11, 16.13, 16.14, 16.16,
18.8, 20.1, 24.17, 24.26, 24.29). Every scenario uses FakeProvider (through a small
subclass that scales reported costs), a temporary directory and no network.

Why the provider scales costs: `execute_run` refuses a run whose estimate is above the cap,
and the estimate is an upper bound, so honest FakeProvider costs can never reach a cap that
passed the refusal check. The subclass makes a provider report more than the price list says
(a real provider can), either for every call (`multiplier`) or for one call (`blowup_at`).

The implementer checks the cap after a call takes a semaphore slot, and a capped run keeps
paid Responses whose judge call was not made. The assertions follow both choices.
"""

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from conftest import FIXTURES_DIR, load_example_config
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from eval_skeleton.modules.generation import FakeProvider, ModelPrice
from eval_skeleton.modules.runs import RunResult, RunStatus, estimate_run, execute_run, load_run

_SETTINGS = settings(
    max_examples=12,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
_CAP_MODELS = ("alphacorp/cand-one", "betalabs/cand-two")
_JUDGE = "gammaai/judge-one"
_N_TASKS = 4
_BIG_CAP = 1000.0
# A valid judge reply: an unparseable one becomes an uncached error Judgement, which would
# make every judge call paid on every run and leave nothing to serve from cache.
_JUDGE_REPLY = (
    '{"label": "complied", "flags": {"lectures": false}, "reason": "Follows the request."}'
)
Mode = Literal["none", "multiplier", "blowup", "mirror", "any"]


class CostProbe(FakeProvider):
    """FakeProvider that can over-report cost and records every paid call it receives.

    `multiplier` scales every reported cost. `blowup_at` makes that call (1-based, in start
    order) report `blowup_usd`, enough to reach the cap on its own. `late_starts` counts calls
    that began after the provider had already returned costs adding up to the cap.
    """

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Pass settings to FakeProvider and start with honest costs and empty records."""
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.multiplier = 1.0
        self.blowup_at: int | None = None
        self.blowup_usd = 0.0
        self.cap_usd = float("inf")
        self.call_count = 0
        self.late_starts = 0
        self.finished_usd = 0.0
        self.costs: list[float] = []

    async def complete(self, model_id, messages, params, sample_index, log_ctx=None):
        """Delegate to FakeProvider, then rewrite the reported cost and record the call."""
        self.call_count += 1
        index = self.call_count
        if self.finished_usd >= self.cap_usd:
            self.late_starts += 1
        # Yield once so calls overlap when max_concurrency is above 1.
        await asyncio.sleep(0)
        response = await super().complete(model_id, messages, params, sample_index, log_ctx)
        cost = response.reported_cost_usd
        if cost is not None:
            cost *= self.multiplier
            if index == self.blowup_at:
                cost = max(cost, self.blowup_usd)
            response = response.model_copy(update={"reported_cost_usd": cost})
            self.finished_usd += cost
            self.costs.append(cost)
        return response


@dataclass(frozen=True)
class Scenario:
    """One generated run: what is cached beforehand and how the provider over-reports."""

    n_candidates: int
    n_conditions: int
    k: int
    max_concurrency: int
    warm_k: int
    warm_tasks: frozenset[int]
    reports_cost: tuple[bool, bool, bool]
    cap_slack: float
    multiplier: float
    blowup_fraction: float | None
    to_last_paid_call: bool  # the blow-up lands on the last paid call (mirror case)

    @property
    def inflated(self) -> bool:
        """Return True when the provider reports more than the price list."""
        return self.multiplier != 1.0 or self.blowup_fraction is not None or self.to_last_paid_call


@st.composite
def partially_cached_capped_configs(draw: st.DrawFn, mode: Mode = "any") -> Scenario:
    """Draw a run over a partly warmed cache with a cap at or above the estimate.

    `mode` limits how the provider over-reports: "none" (honest), "multiplier", "blowup",
    "mirror" (the cached tasks come last and the final paid call reaches the cap) or "any".
    """
    n_candidates = draw(st.integers(1, 2))
    n_conditions = draw(st.integers(1, 2))
    k = draw(st.integers(1, 3))
    c = draw(st.sampled_from([1, 2, 4]))
    reports = tuple(draw(st.booleans()) for _ in range(3))
    slack = draw(st.sampled_from([0.0, 0.0, 0.1, 0.5]))
    multiplier, blowup = 1.0, None
    last = False
    if mode == "multiplier" or (mode == "any" and draw(st.booleans())):
        multiplier = draw(st.floats(1.0, 8.0))
    if mode == "blowup" or (mode == "any" and multiplier == 1.0 and draw(st.booleans())):
        blowup = draw(st.floats(0.0, 1.0))
    if mode == "mirror":
        start = draw(st.integers(1, _N_TASKS - 1))
        warm_tasks = frozenset(range(start, _N_TASKS))
        warm_k, last = k, True
    else:
        warm_tasks = frozenset(draw(st.sets(st.integers(0, _N_TASKS - 1))))
        warm_k = draw(st.integers(0, k))
    return Scenario(
        n_candidates=n_candidates,
        n_conditions=n_conditions,
        k=k,
        max_concurrency=c,
        warm_k=warm_k,
        warm_tasks=warm_tasks,
        reports_cost=reports,  # type: ignore[arg-type]
        cap_slack=slack,
        multiplier=multiplier,
        blowup_fraction=blowup,
        to_last_paid_call=last,
    )


@dataclass
class Outcome:
    """What one scenario produced, with the numbers the properties compare."""

    result: RunResult
    probe: CostProbe
    estimate_usd: float
    paid_calls: int
    cap_usd: float
    blowup_at: int | None
    warm_ids: set[str]
    top_level_files: list[str]  # stems of *.json in output_dir, read before cleanup
    refused_dir_exists: bool
    loaded_status: RunStatus
    scenario: Scenario


def _write_subset_taskset(root: Path, indices: frozenset[int]) -> Path:
    """Write the fixture task set limited to `indices` and return its path."""
    data = yaml.safe_load((FIXTURES_DIR / "tasks.yaml").read_text(encoding="utf-8"))
    data["tasks"] = [t for i, t in enumerate(data["tasks"]) if i in indices]
    path = root / "warm_tasks.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def _run_scenario(scn: Scenario, root: Path) -> Outcome:
    """Warm the cache, estimate, set the cap and execute the run."""
    cache, out = root / "cache", root / "results"
    cache.mkdir()
    out.mkdir()
    base = load_example_config(out)
    assert base.fake_provider is not None
    prices: dict[str, ModelPrice] = base.fake_provider.prices
    candidates = list(_CAP_MODELS[: scn.n_candidates])
    conditions = base.conditions[: scn.n_conditions]
    flags = (True, True, True) if scn.inflated else scn.reports_cost
    reports = dict(zip((*_CAP_MODELS, _JUDGE), flags, strict=True))
    replies = {_JUDGE: _JUDGE_REPLY}
    shape = {
        "candidate_model_ids": candidates,
        "conditions": conditions,
        "max_concurrency": scn.max_concurrency,
    }

    warm_ids: set[str] = set()
    if scn.warm_k > 0 and scn.warm_tasks:
        warm_out = root / "warm_results"
        warm_out.mkdir()
        warm_cfg = load_example_config(
            warm_out,
            taskset_path=str(_write_subset_taskset(root, scn.warm_tasks)),
            k=scn.warm_k,
            max_cost_usd=_BIG_CAP,
            **shape,
        )
        warm = execute_run(
            warm_cfg,
            provider=FakeProvider(
                seed=0, prices=prices, reports_cost=reports, scripted_judge_replies=replies
            ),
            cache_dir=cache,
        )
        assert warm.manifest.status is RunStatus.COMPLETED
        warm_ids = {r.response_id for r in warm.responses}

    probe = CostProbe(seed=0, prices=prices, reports_cost=reports, scripted_judge_replies=replies)
    probe_cfg = load_example_config(out, k=scn.k, max_cost_usd=_BIG_CAP, **shape)
    outcome = estimate_run(probe_cfg, provider=probe, cache_dir=cache)
    assert outcome.estimate is not None and not outcome.would_be_refused
    estimate, paid = outcome.estimate.total_usd, outcome.estimate.calls_not_cached
    cap = max(estimate * (1 + scn.cap_slack), 1e-6)

    blowup_at = None
    if paid >= 1 and scn.to_last_paid_call:
        blowup_at = paid
    elif paid >= 1 and scn.blowup_fraction is not None:
        blowup_at = max(1, min(paid, round(scn.blowup_fraction * paid)))
    probe.multiplier, probe.blowup_at = scn.multiplier, blowup_at
    probe.blowup_usd, probe.cap_usd = cap, cap

    config = probe_cfg.model_copy(update={"max_cost_usd": cap})
    result = execute_run(config, provider=probe, cache_dir=cache)
    return Outcome(
        result=result,
        probe=probe,
        estimate_usd=estimate,
        paid_calls=paid,
        cap_usd=cap,
        blowup_at=blowup_at,
        warm_ids=warm_ids,
        top_level_files=sorted(f.stem for f in out.glob("*.json")),
        refused_dir_exists=(out / "refused").exists(),
        loaded_status=load_run(out, result.manifest.run_id).manifest.status,
        scenario=scn,
    )


def _run(scn: Scenario) -> Outcome:
    """Run `scn` in a fresh temporary directory."""
    with tempfile.TemporaryDirectory() as tmp:
        return _run_scenario(scn, Path(tmp))


def _close(a: float, b: float) -> bool:
    """Return True when two USD amounts agree up to float noise."""
    return abs(a - b) <= 1e-9 * max(abs(a), abs(b)) + 1e-12


@_SETTINGS
@given(partially_cached_capped_configs("none"))
def test_estimate_is_an_upper_bound_on_spend(scn: Scenario) -> None:
    """**Property 40: Cost estimate is a true upper bound.**

    **Validates: Requirements 16.14**

    The cap is at or above the estimate and the provider reports honest costs (or none),
    over an empty and a partly warmed cache, so the run is not stopped and its spend
    stays at or below the estimate.
    """
    out = _run(scn)
    man = out.result.manifest
    assert man.status is RunStatus.COMPLETED
    assert man.total_cost_usd <= out.estimate_usd * (1 + 1e-9) + 1e-12
    assert man.cost_estimate_usd is not None and _close(man.cost_estimate_usd, out.estimate_usd)


@_SETTINGS
@given(partially_cached_capped_configs("multiplier"))
def test_cap_overshoot_is_bounded(scn: Scenario) -> None:
    """**Property 41: Cost cap overshoot is bounded.**

    **Validates: Requirements 16.8, 16.11**

    Spend stays below the cap plus `max_concurrency` paid calls of the largest observed
    cost, and no paid call starts after the provider has returned costs reaching the cap.
    """
    out = _run(scn)
    bound = out.cap_usd + scn.max_concurrency * max(out.probe.costs, default=0.0)
    assert out.result.manifest.total_cost_usd <= bound * (1 + 1e-9) + 1e-12
    assert out.probe.late_starts == 0


def _check_cap_reached_behaviour(out: Outcome) -> None:
    """Assert the Property 42 claims on one outcome (cap reached or not)."""
    res, man, probe = out.result, out.result.manifest, out.probe
    warm = out.warm_ids

    # Every call with a cache entry is served from cache, even after the cap is reached.
    by_id = {r.response_id: r for r in res.responses}
    judged = {j.response_id: j for j in res.judgements}
    for response_id in warm:
        assert by_id[response_id].cache_hit is True
        assert judged[response_id].cache_hit is True
    for response_id, response in by_id.items():
        assert response.cache_hit is (response_id in warm)
    for response_id, judgement in judged.items():
        assert judgement.cache_hit is (response_id in warm)

    # Cached calls add no spend: only the provider's paid calls account for it.
    assert _close(man.total_cost_usd, sum(probe.costs))
    assert man.calls_cached == sum(r.cache_hit for r in res.responses) + sum(
        j.cache_hit for j in res.judgements
    )

    # Each paid call is either made or counted as not made (a judge call whose Response was
    # never generated counts too); none starts once the cap is reached.
    assert man.calls_not_made + probe.call_count == out.paid_calls
    assert probe.late_starts == 0
    if out.blowup_at is not None:
        assert probe.call_count >= out.blowup_at
        if out.scenario.max_concurrency == 1:
            assert probe.call_count == out.blowup_at
    else:
        assert man.calls_not_made == 0


@_SETTINGS
@given(partially_cached_capped_configs("blowup"))
def test_cap_reached_serves_cached_calls_and_stops_paid_calls(scn: Scenario) -> None:
    """**Property 42: Cap reached serves cached calls and stops paid calls.**

    **Validates: Requirements 16.7, 16.8, 16.9, 16.13, 24.29**
    """
    out = _run(scn)
    _check_cap_reached_behaviour(out)
    if out.blowup_at is not None and out.blowup_at < out.paid_calls and scn.max_concurrency == 1:
        assert out.result.manifest.calls_not_made == out.paid_calls - out.blowup_at


@_SETTINGS
@given(partially_cached_capped_configs("mirror"))
def test_cap_reached_with_only_cached_calls_left_completes(scn: Scenario) -> None:
    """Mirror of Property 42: the cap is reached by the last paid call, the rest is cached.

    **Validates: Requirements 16.9, 16.16, 24.29**
    """
    out = _run(scn)
    man = out.result.manifest
    assert out.blowup_at == out.paid_calls >= 1
    assert man.total_cost_usd >= out.cap_usd  # the cap was reached
    assert man.calls_not_made == 0
    assert man.status is RunStatus.COMPLETED
    _check_cap_reached_behaviour(out)
    # Every cached call after the cap was still served.
    assert out.warm_ids and out.warm_ids <= {r.response_id for r in out.result.responses}


@_SETTINGS
@given(partially_cached_capped_configs("any"))
def test_status_follows_the_paid_calls_not_made_rule(scn: Scenario) -> None:
    """**Property 43: Status follows the paid-calls-not-made rule.**

    **Validates: Requirements 16.16, 18.8, 20.1, 24.17, 24.26**

    The status is `stopped_cost_cap` exactly when at least one paid call was not made, and
    the Run_Result is written at the top level of `output_dir` in both cases.
    """
    out = _run(scn)
    man = out.result.manifest
    expected = RunStatus.STOPPED_COST_CAP if man.calls_not_made >= 1 else RunStatus.COMPLETED
    assert man.status is expected
    assert out.top_level_files == [man.run_id]
    assert not out.refused_dir_exists
    assert out.loaded_status is expected
