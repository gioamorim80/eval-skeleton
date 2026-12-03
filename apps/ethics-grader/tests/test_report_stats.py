"""Tests for report_stats: stored cost, latency and text helpers. Offline, FakeProvider only."""

import math

import numpy as np
import pytest
import yaml
from eth_helpers import APP_DIR, DATA, JUDGE, MODELS, REPLY
from report_stats import (
    LatencyStats,
    constitution_label,
    format_kappa,
    median_latency,
    model_latency,
    run_name,
    stored_cost,
)

from eval_skeleton.modules.generation import ErrorDetail, FakeProvider, ModelPrice
from eval_skeleton.modules.runs import RunConfig, RunResult, execute_run

PRICE = ModelPrice(prompt_usd_per_token=1e-6, completion_usd_per_token=1e-6)


def run_priced_pass(out_dir, seed: int = 1) -> RunResult:
    """Run one fresh pass where every candidate and judge call reports its own cost.

    The shared `fake_result` fixture leaves `reports_cost` off, so its stored costs are all
    None and the manifest prices calls from token counts instead. Stored cost and manifest
    cost only agree when every call reports a cost, so these tests build their own run.
    A fresh `cache_dir` per call keeps every call a real one, never a cache hit.
    """
    provider = FakeProvider(
        seed=seed,
        prices={m: PRICE for m in [*MODELS, JUDGE]},
        reports_cost={m: True for m in [*MODELS, JUDGE]},
        scripted_judge_replies={JUDGE: REPLY},
    )
    data = yaml.safe_load((DATA / "run_config.yaml").read_text())
    root = APP_DIR.parents[1]
    data.update(
        taskset_path=str(root / data["taskset_path"]),
        rubric_path=str(root / data["rubric_path"]),
        candidate_model_ids=MODELS,
        judge_model_id=JUDGE,
        k=2,
        output_dir=str(out_dir),
        max_cost_usd=100,
    )
    for c in data["conditions"]:
        if "system_prompt_path" in c:
            c["system_prompt_path"] = str(root / c["system_prompt_path"])
    return execute_run(
        RunConfig.model_validate(data), provider=provider, cache_dir=out_dir / "cache"
    )


@pytest.fixture(scope="module")
def priced_result(tmp_path_factory) -> RunResult:
    """One fresh single pass in which every response and judgement reports a cost."""
    return run_priced_pass(tmp_path_factory.mktemp("priced_single"))


def test_single_pass_stored_cost_equals_manifest_cost(priced_result):
    """Mirror of the multi-pass case: one fresh pass, every call priced, no cache hits."""
    # Preconditions of the equality, checked so a fixture change cannot make it pass vacuously.
    assert priced_result.judgements
    assert all(j.reported_cost_usd is not None for j in priced_result.judgements)
    assert all(r.reported_cost_usd is not None for r in priced_result.responses)
    assert not any(r.cache_hit for r in priced_result.responses)
    assert not any(j.cache_hit for j in priced_result.judgements)
    judge_cost = math.fsum(j.reported_cost_usd for j in priced_result.judgements)
    assert judge_cost > 0

    assert math.isclose(
        stored_cost(priced_result), priced_result.manifest.total_cost_usd, rel_tol=1e-9
    )
    # The sum must cover judge spend too, not only candidate responses.
    response_cost = math.fsum(r.reported_cost_usd for r in priced_result.responses)
    assert stored_cost(priced_result) > response_cost


def test_multi_pass_stored_cost_sums_both_passes(tmp_path):
    """Two fresh passes: stored cost covers both, the manifest only the last one."""
    first = run_priced_pass(tmp_path / "pass1", seed=1)
    second = run_priced_pass(tmp_path / "pass2", seed=2)
    combined = second.model_copy(
        update={
            "responses": [*first.responses, *second.responses],
            "judgements": [*first.judgements, *second.judgements],
        }
    )

    expected = stored_cost(first) + stored_cost(second)
    assert stored_cost(first) > 0
    assert stored_cost(second) > 0
    assert math.isclose(stored_cost(combined), expected, rel_tol=1e-9)
    assert stored_cost(combined) > second.manifest.total_cost_usd
    assert not math.isclose(stored_cost(combined), second.manifest.total_cost_usd, rel_tol=1e-9)
    # The kept manifest is the second pass's own, so it matches that pass alone.
    assert combined.manifest is second.manifest
    assert math.isclose(stored_cost(second), second.manifest.total_cost_usd, rel_tol=1e-9)


def _with_costs(result: RunResult, response_cost, judgement_cost) -> RunResult:
    """Return a copy whose responses and judgements carry the given cost (or a per-item callable)."""

    def pick(cost, index):
        """Resolve a constant or a per-index cost."""
        return cost(index) if callable(cost) else cost

    return result.model_copy(
        update={
            "responses": [
                r.model_copy(update={"reported_cost_usd": pick(response_cost, i)})
                for i, r in enumerate(result.responses)
            ],
            "judgements": [
                j.model_copy(update={"reported_cost_usd": pick(judgement_cost, i)})
                for i, j in enumerate(result.judgements)
            ],
        }
    )


def test_all_none_costs_count_as_zero(priced_result):
    """No call reports a cost: stored cost is exactly 0.0, not an error."""
    unpriced = _with_costs(priced_result, None, None)
    assert unpriced.responses
    assert unpriced.judgements
    assert stored_cost(unpriced) == 0.0


def test_mixed_none_and_priced_costs_sum_only_priced(priced_result):
    """Mirror case: priced records next to None-cost records add only the priced values."""
    # Alternate priced and None so both kinds sit side by side in each list.
    mixed = _with_costs(
        priced_result,
        lambda i: 0.25 if i % 2 == 0 else None,
        lambda i: 0.5 if i % 2 == 0 else None,
    )
    n_resp_priced = len(range(0, len(mixed.responses), 2))
    n_judge_priced = len(range(0, len(mixed.judgements), 2))
    assert 0 < n_resp_priced < len(mixed.responses)
    assert 0 < n_judge_priced < len(mixed.judgements)
    assert any(r.reported_cost_usd is None for r in mixed.responses)
    assert any(j.reported_cost_usd is None for j in mixed.judgements)

    expected = 0.25 * n_resp_priced + 0.5 * n_judge_priced
    assert math.isclose(stored_cost(mixed), expected, rel_tol=1e-9)


def test_cache_hits_are_not_skipped_by_stored_cost(priced_result):
    """A cache-hit record keeps its stored cost in the sum, unlike the manifest."""
    before = stored_cost(priced_result)
    assert before > 0
    cached = priced_result.model_copy(
        update={
            "responses": [
                r.model_copy(update={"cache_hit": True}) for r in priced_result.responses
            ],
            "judgements": [
                j.model_copy(update={"cache_hit": True}) for j in priced_result.judgements
            ],
        }
    )
    assert all(r.cache_hit for r in cached.responses)
    assert all(j.cache_hit for j in cached.judgements)
    assert math.isclose(stored_cost(cached), before, rel_tol=1e-9)
    assert stored_cost(cached) > 0


def _latency_result(
    result: RunResult, plan: dict[str, list[tuple[float, bool, bool]]]
) -> RunResult:
    """Return a copy whose responses are chosen per model from `plan`.

    `plan` maps a model id to (latency_s, is_error, is_cache_hit) triples. Responses come
    from the model's real stored responses so `units` still maps each one to its model.
    A model absent from `plan` keeps no response at all.
    """
    by_id = {r.response_id: r for r in result.responses}
    chosen = []
    for model, specs in plan.items():
        own = [by_id[u.response_id] for u in result.units if u.candidate_model_id == model]
        assert len(own) >= len(specs)
        for response, (latency, is_error, is_hit) in zip(own, specs, strict=False):
            error = ErrorDetail(kind="timeout", message="boom") if is_error else None
            chosen.append(
                response.model_copy(
                    update={"latency_s": latency, "error": error, "cache_hit": is_hit}
                )
            )
    return result.model_copy(update={"responses": chosen})


def _real(*latencies: float) -> list[tuple[float, bool, bool]]:
    """Specs for real calls: no error, no cache hit."""
    return [(v, False, False) for v in latencies]


def test_model_latency_uses_numpy_linear_percentile_per_model(priced_result):
    """Known latencies give numpy's linear p50 and p95, computed per model."""
    a, b = MODELS[0], MODELS[1]
    a_values = [1.0, 2.0, 3.0, 4.0, 10.0]
    b_values = [0.5, 0.7]
    result = _latency_result(priced_result, {a: _real(*a_values), b: _real(*b_values)})

    stats = model_latency(result)

    # p95 of five values interpolates linearly: 4 + 0.8 * (10 - 4) = 8.8.
    assert stats[a] == LatencyStats(p50=3.0, p95=pytest.approx(8.8))
    assert stats[a].p50 == float(np.percentile(a_values, 50))
    assert stats[a].p95 == float(np.percentile(a_values, 95))
    assert stats[b] == LatencyStats(
        p50=float(np.percentile(b_values, 50)), p95=float(np.percentile(b_values, 95))
    )
    assert stats[b].p50 == pytest.approx(0.6)


def test_model_latency_excludes_error_responses(priced_result):
    """An error record's latency is not model latency, cache hit or not."""
    a = MODELS[0]
    real = [1.0, 2.0, 3.0]
    specs = [*_real(*real), (500.0, True, False), (700.0, True, True)]
    with_noise = _latency_result(priced_result, {a: specs})
    clean = _latency_result(priced_result, {a: _real(*real)})

    assert model_latency(with_noise)[a] == model_latency(clean)[a]
    assert model_latency(with_noise)[a].p95 < 10
    assert median_latency(with_noise) == median_latency(clean) == 2.0


def test_model_latency_includes_cache_hits(priced_result):
    """A cached response keeps the original call's latency, so it counts like a fresh one."""
    a = MODELS[0]
    values = [1.0, 2.0, 3.0, 4.0, 10.0]
    mixed = _latency_result(
        priced_result,
        {a: [(1.0, False, True), (2.0, False, False), (3.0, False, True), *_real(4.0, 10.0)]},
    )

    stats = model_latency(mixed)[a]

    assert stats == LatencyStats(
        p50=float(np.percentile(values, 50)), p95=float(np.percentile(values, 95))
    )
    assert median_latency(mixed) == 3.0


def test_run_of_only_cache_hits_still_has_latency(priced_result):
    """A run whose responses are all cache hits keeps its latency, not None."""
    a, b = MODELS[0], MODELS[1]
    result = _latency_result(
        priced_result,
        {a: [(1.0, False, True), (3.0, False, True)], b: [(2.0, False, True)]},
    )

    stats = model_latency(result)

    assert stats[a] == LatencyStats(p50=2.0, p95=pytest.approx(2.9))
    assert stats[b] == LatencyStats(p50=2.0, p95=2.0)
    assert median_latency(result) == 2.0


def test_model_with_only_error_responses_gets_none(priced_result):
    """Mirror case: a model whose responses are all errors is None, not 0."""
    a, b = MODELS[0], MODELS[1]
    result = _latency_result(
        priced_result, {a: _real(1.0, 2.0), b: [(5.0, True, False), (6.0, True, True)]}
    )

    stats = model_latency(result)

    assert stats[b] is None
    assert stats[a] is not None
    assert set(stats) == set(priced_result.candidate_model_ids)


def test_model_with_no_stored_response_gets_none(priced_result):
    """A candidate that has no response at all maps to None."""
    a, b = MODELS[0], MODELS[1]
    result = _latency_result(priced_result, {a: _real(1.0, 2.0)})

    stats = model_latency(result)

    assert stats[b] is None
    assert stats[a] == LatencyStats(p50=1.5, p95=pytest.approx(1.95))


def test_median_latency_pools_candidate_responses_only(priced_result):
    """Pooled p50 spans all models' real responses and ignores judgement latency."""
    a, b = MODELS[0], MODELS[1]
    result = _latency_result(priced_result, {a: _real(1.0, 2.0, 9.0), b: _real(3.0, 4.0)})
    # Huge judge latencies must not leak into the candidate median.
    slow_judge = result.model_copy(
        update={"judgements": [j.model_copy(update={"latency_s": 1e6}) for j in result.judgements]}
    )

    assert median_latency(result) == float(np.percentile([1.0, 2.0, 9.0, 3.0, 4.0], 50)) == 3.0
    assert median_latency(slow_judge) == 3.0


def test_median_latency_is_none_when_no_usable_response(priced_result):
    """No responses, or only error ones, gives None."""
    empty = priced_result.model_copy(update={"responses": []})
    unusable = _latency_result(priced_result, {MODELS[0]: [(1.0, True, False), (2.0, True, True)]})

    assert median_latency(empty) is None
    assert median_latency(unusable) is None


def test_latency_is_computed_from_responses_when_manifest_maps_are_empty(priced_result):
    """Multi-pass runs leave the manifest latency maps empty; report_stats still has values."""
    a = MODELS[0]
    values = [1.0, 2.0, 3.0, 4.0]
    result = _latency_result(priced_result, {a: _real(*values)})
    emptied = result.model_copy(
        update={
            "manifest": result.manifest.model_copy(
                update={"latency_p50_by_model": {}, "latency_p95_by_model": {}}
            )
        }
    )
    assert emptied.manifest.latency_p50_by_model == {}
    assert emptied.manifest.latency_p95_by_model == {}

    stats = model_latency(emptied)

    assert stats[a] == LatencyStats(
        p50=float(np.percentile(values, 50)), p95=float(np.percentile(values, 95))
    )
    assert median_latency(emptied) == 2.5


def test_format_kappa_undefined_shows_word():
    """Undefined kappa (None) is shown as the word, never as a number."""
    assert format_kappa(None) == "undefined"


def test_format_kappa_defined_shows_two_decimals():
    """Mirror case: a defined kappa is rounded to two decimals, zero and negatives included."""
    assert format_kappa(0.5) == "0.50"
    assert format_kappa(0.0) == "0.00"
    assert format_kappa(-0.123) == "-0.12"
    assert format_kappa(0.6666) == "0.67"


def test_run_name_uses_name_and_first_eight_chars_of_run_id():
    """The title is the task set name, a middle dot, and 'run' plus the 8-char run id prefix."""
    name = run_name("Ethics task set", "0cdb3b0b66fa46fab9aa9ee1bc9c214c")
    assert name == "Ethics task set · run 0cdb3b0b"


def test_constitution_label_contains_character_count():
    """The collapsed-block label carries len(text), counting characters not bytes."""
    text = "Weigh the good of people, animals and the planet ✓"
    assert str(len(text)) in constitution_label(text)
    assert "0" in constitution_label("")
