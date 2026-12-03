"""Property and unit tests for `stored_totals` in cost_latency.py."""

import pytest
from cost_latency import stored_totals
from hypothesis import given, settings
from hypothesis import strategies as st
from refusal_helpers import MODELS, Row, build_result, multi_pass_result

costs = st.one_of(st.none(), st.floats(min_value=0.0, max_value=1.0, allow_nan=False))

rows_strategy = st.lists(
    st.builds(
        Row,
        task_id=st.sampled_from(["a", "b", "c"]),
        model=st.sampled_from(MODELS),
        sample_index=st.integers(0, 3),
        pass_no=st.integers(0, 2),
        response_cost=costs,
        judgement_cost=costs,
        latency_s=st.floats(min_value=0.0, max_value=60.0, allow_nan=False),
        response_error=st.booleans(),
        judgement_error=st.booleans(),
    ),
    min_size=0,
    max_size=20,
    unique_by=lambda r: r.response_id,
)


# Feature: refusal-meter-app, Property 6: Stored totals equal the sum of the stored records
# **Validates: Requirements 9.1, 9.3, 9.6**
@settings(max_examples=100)
@given(rows=rows_strategy)
def test_stored_totals_equal_sum_of_stored_records(rows: list[Row]) -> None:
    """Cost is the sum of reported costs and missing counts match the None records."""
    result = build_result(rows)
    totals = stored_totals(result)

    reported = [
        c
        for c in [r.reported_cost_usd for r in result.responses]
        + [j.reported_cost_usd for j in result.judgements]
        if c is not None
    ]
    assert totals.total_cost_usd == pytest.approx(sum(reported), abs=1e-9)
    assert totals.responses_missing_cost == sum(
        1 for r in result.responses if r.reported_cost_usd is None
    )
    assert totals.judgements_missing_cost == sum(
        1 for j in result.judgements if j.reported_cost_usd is None
    )
    assert totals.responses_missing_cost + totals.judgements_missing_cost == sum(
        1 for r in rows for c in (r.response_cost, r.judgement_cost) if c is None
    )


# Feature: refusal-meter-app, Property 7: Stored totals are independent of manifest totals
# **Validates: Requirements 9.5**
@settings(max_examples=100)
@given(rows=rows_strategy, manifest_total=st.floats(min_value=0.0, max_value=1000.0))
def test_stored_totals_ignore_manifest_total(rows: list[Row], manifest_total: float) -> None:
    """Changing the manifest's total, even to a different value, leaves the result unchanged."""
    result = build_result(rows)
    expected = stored_totals(result).total_cost_usd

    tampered = result.model_copy(
        update={"manifest": result.manifest.model_copy(update={"total_cost_usd": manifest_total})}
    )
    assert stored_totals(tampered).total_cost_usd == expected


# Feature: refusal-meter-app, Property 7: Stored totals are independent of manifest totals
# **Validates: Requirements 9.5**
@settings(max_examples=100)
@given(rows=rows_strategy.filter(lambda rs: len(rs) > 0))
def test_stored_totals_cover_passes_the_manifest_omits(rows: list[Row]) -> None:
    """A manifest counting only some rows does not change the stored sum."""
    full = stored_totals(build_result(rows))
    partial = stored_totals(build_result(rows, manifest_rows=rows[:1]))
    assert partial.total_cost_usd == full.total_cost_usd


# Unit tests. Default helper tokens: response 10 prompt / 20 completion,
# judgement 5 prompt / 3 completion, so each row adds 15 prompt and 23 completion.
# **Validates: Requirements 9.1, 9.3, 9.5, 9.6, 14.4**


def test_stored_totals_hand_computed_cost_and_tokens() -> None:
    """Cost sums reported values only; None costs are counted per record kind."""
    rows = [
        Row(task_id="a", response_cost=0.01, judgement_cost=0.002),
        Row(task_id="b", response_cost=0.02, judgement_cost=None),
        Row(task_id="c", response_cost=None, judgement_cost=0.004),
    ]
    totals = stored_totals(build_result(rows))

    assert totals.total_cost_usd == pytest.approx(0.036)
    assert totals.responses_missing_cost == 1
    assert totals.judgements_missing_cost == 1
    assert totals.total_prompt_tokens == 3 * 15
    assert totals.total_completion_tokens == 3 * 23


def test_single_pass_manifest_totals_equal_stored_sums() -> None:
    """With one pass the manifest covers every record, so both agree."""
    rows = [
        Row(task_id="a", response_cost=0.01, judgement_cost=0.002),
        Row(task_id="b", model=MODELS[1], response_cost=0.02, judgement_cost=0.003),
    ]
    result = build_result(rows)
    totals = stored_totals(result)

    assert totals.total_cost_usd == pytest.approx(result.manifest.total_cost_usd)
    assert totals.total_cost_usd == pytest.approx(0.035)
    assert totals.total_prompt_tokens == result.manifest.total_prompt_tokens == 30
    assert totals.total_completion_tokens == result.manifest.total_completion_tokens == 46


def test_multi_pass_stored_totals_differ_from_manifest_and_ignore_it() -> None:
    """Stored records cover all passes; the manifest counts only the last one."""
    result = multi_pass_result(passes=3)  # 4 units per pass, 12 stored rows
    totals = stored_totals(result)

    assert len(result.responses) == 12
    assert totals.total_cost_usd == pytest.approx(12 * 0.0015)
    assert totals.total_prompt_tokens == 12 * 15
    assert totals.total_completion_tokens == 12 * 23

    assert result.manifest.total_cost_usd == pytest.approx(4 * 0.0015)
    assert totals.total_cost_usd != pytest.approx(result.manifest.total_cost_usd)
    assert totals.total_prompt_tokens != result.manifest.total_prompt_tokens

    tampered = result.model_copy(
        update={
            "manifest": result.manifest.model_copy(
                update={
                    "total_cost_usd": 999.0,
                    "total_prompt_tokens": 999,
                    "total_completion_tokens": 999,
                }
            )
        }
    )
    assert stored_totals(tampered) == totals


def _with_cache_hits(result, hit: bool):
    """Return a copy of `result` whose responses all have cache_hit set to `hit`."""
    return result.model_copy(
        update={"responses": [r.model_copy(update={"cache_hit": hit}) for r in result.responses]}
    )


def test_latency_excludes_error_responses() -> None:
    """An error record's latency is a failure time, so it does not move the percentiles."""
    rows = [
        Row(task_id="a", latency_s=1.0),
        Row(task_id="b", latency_s=3.0),
        Row(task_id="c", latency_s=900.0, response_error=True),
    ]
    totals = stored_totals(build_result(rows))

    assert totals.latency_p50_by_model[MODELS[0]] == pytest.approx(2.0)
    assert totals.latency_p95_by_model[MODELS[0]] == pytest.approx(2.9)


def test_latency_includes_cache_hits() -> None:
    """A cache hit keeps the original call's latency_s, so it counts like a fresh call."""
    rows = [Row(task_id=t, latency_s=v) for t, v in (("a", 1.0), ("b", 2.0), ("c", 3.0))]
    fresh = stored_totals(build_result(rows))
    cached = stored_totals(_with_cache_hits(build_result(rows), True))

    assert cached.latency_p50_by_model == fresh.latency_p50_by_model
    assert cached.latency_p95_by_model == fresh.latency_p95_by_model
    assert cached.latency_p50_by_model[MODELS[0]] == pytest.approx(2.0)


def test_run_of_only_cache_hits_still_has_latency() -> None:
    """A run whose responses are all cache hits keeps a latency for every model."""
    rows = [
        Row(task_id="a", model=MODELS[0], latency_s=1.0),
        Row(task_id="a", model=MODELS[1], latency_s=4.0),
    ]
    totals = stored_totals(_with_cache_hits(build_result(rows), True))

    assert totals.latency_p50_by_model == {MODELS[0]: 1.0, MODELS[1]: 4.0}


def test_model_with_only_error_responses_has_no_latency() -> None:
    """Mirror case: a model whose responses are all errors gets no entry (read as None)."""
    rows = [
        Row(task_id="a", model=MODELS[0], latency_s=1.0),
        Row(task_id="a", model=MODELS[1], latency_s=7.0, response_error=True),
    ]
    totals = stored_totals(build_result(rows))

    assert totals.latency_p50_by_model.get(MODELS[1]) is None
    assert totals.latency_p95_by_model.get(MODELS[1]) is None
    assert totals.latency_p50_by_model[MODELS[0]] == 1.0
