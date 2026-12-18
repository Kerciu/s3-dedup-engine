"""Tests of the FinOps model of the target AWS architecture (Task 10)."""

from __future__ import annotations

import csv
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finops as fo  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def flat(p: fo.Pricing) -> fo.Pricing:
    """Single S3 tier, so the closed forms apply exactly."""
    return replace(p, s3_tiers=((math.inf, p.s3_tiers[0][1]),))


# --------------------------------------------------------------- call counts
# Read from the handlers (lambdafn incoming.go/results.go, ingest.go,
# data_api.py) and checked against the storagetest fakes and the Data API
# Stubber tests; see raport_finops.md, section 3.
EXPECTED_CALLS = {
    "new": dict(
        s3_put=2,
        s3_copy=1,
        s3_get=2,
        s3_head=1,
        s3_delete=1,
        ddb_reads=1,
        ddb_writes=4,
        sqs_incoming=1,
        sqs_semantic=1,
        sqs_results=1,
        gw_binary=1,
        gw_final=1,
        ai_calls=1,
        data_api=7,
        pg_statements=5,
    ),
    "exact": dict(
        s3_put=2,
        s3_copy=0,
        s3_get=1,
        s3_head=0,
        s3_delete=1,
        ddb_reads=2,
        ddb_writes=2,
        sqs_incoming=1,
        sqs_semantic=0,
        sqs_results=0,
        gw_binary=1,
        gw_final=0,
        ai_calls=0,
        data_api=0,
        pg_statements=0,
    ),
    "similar": dict(
        s3_put=2,
        s3_copy=0,
        s3_get=2,
        s3_head=1,
        s3_delete=1,
        ddb_reads=1,
        ddb_writes=2,
        sqs_incoming=1,
        sqs_semantic=1,
        sqs_results=1,
        gw_binary=1,
        gw_final=1,
        ai_calls=1,
        data_api=7,
        pg_statements=5,
    ),
    "substituted": dict(
        s3_put=2,
        s3_copy=1,
        s3_get=2,
        s3_head=1,
        s3_delete=3,
        ddb_reads=2,
        ddb_writes=6,
        sqs_incoming=1,
        sqs_semantic=1,
        sqs_results=1,
        gw_binary=1,
        gw_final=1,
        ai_calls=1,
        data_api=8,
        pg_statements=6,
    ),
}


@pytest.mark.parametrize("outcome", fo.OUTCOMES)
def test_scenario_calls_match_the_recorded_counts(outcome):
    """EXPECTED_CALLS restates results/finops/call_counts_lambdafn-aws-2026-12-18.txt
    (storagetest fakes) and the Data API Stubber sequences; it pins the model."""
    sc = fo.build_scenarios()[outcome]
    for name, expected in EXPECTED_CALLS[outcome].items():
        assert getattr(sc, name) == expected, name


def test_data_api_calls_are_begin_executes_commit():
    """Begin + Execute (lock, decision select, nearest, ...) + Commit."""
    for sc in fo.build_scenarios().values():
        if sc.ai_calls:
            assert sc.data_api == sc.pg_statements + 2


def test_sqs_requests_per_queue_message():
    infra = fo.Infra()
    sc = fo.build_scenarios()
    # Send + Receive + Delete on each queue a message passes through
    assert fo.sqs_requests(sc["new"], infra) == 9
    assert fo.sqs_requests(sc["exact"], infra) == 3  # dedup-incoming only
    batched = replace(infra, sqs_msgs_per_receive=10)
    assert fo.sqs_requests(sc["new"], batched) == pytest.approx(3 * 1.2)


def test_similar_chunk_hit_adds_a_read_and_hash_time():
    hit = fo.build_scenarios(similar_chunk_hit=0.5)
    assert hit["similar"].ddb_reads == pytest.approx(1.5)
    assert hit["substituted"].ddb_reads == pytest.approx(2.5)
    infra = fo.Infra()
    gw_hit, _ = fo.lambda_gb_seconds(hit["similar"], infra)
    gw_base, _ = fo.lambda_gb_seconds(fo.build_scenarios()["similar"], infra)
    assert gw_hit - gw_base == pytest.approx(0.5 * infra.gw_full_hash_ms / 1000 * 0.5)


# --------------------------------------------------------------- variants
def test_local_and_rds_micro_variants_are_gone():
    assert set(fo.BACKENDS) == {
        "aurora_pause",
        "aurora_min",
        "aurora_proxy",
        "s3vectors",
    }
    for name in ("local", "rds_micro", "local_F10"):
        assert name not in fo.BACKENDS
        assert name not in fo.PLOT_NAMES
    assert not hasattr(fo, "sweep_fixed_rows")
    assert not hasattr(fo, "SWEEP_LOCAL_FIXED")
    for region in fo.REGION_PRICES.values():
        assert not any(key.startswith("rds_") for key in region)
    with pytest.raises(ValueError):
        fo.once_costs(
            fo.build_scenarios()["new"],
            fo.Workload(),
            fo.Infra(backend="local"),
            fo.pricing_for(),
        )


def test_proxy_variant_has_no_data_api_and_pays_endpoints():
    p = fo.pricing_for("eu-central-1")
    sc = fo.build_scenarios()["new"]
    proxy = fo.once_costs(sc, fo.Workload(), fo.Infra(backend="aurora_proxy"), p)
    assert proxy["data_api"] == 0 and proxy["rds_proxy"] > 0
    fixed = fo.fixed_month_costs(fo.Infra(backend="aurora_proxy"), p)
    assert fixed["vpc_endpoints"] == pytest.approx(2 * 2 * 730 * 0.012)
    assert fixed["aurora_min_acu"] == pytest.approx(0.5 * 730 * 0.14)
    assert fixed["rds_proxy"] == pytest.approx(0.5 * 730 * 0.018)
    pause = fo.fixed_month_costs(fo.Infra(backend="aurora_pause"), p)
    assert pause["aurora_min_acu"] == 0 and pause["secrets"] == 0.40


def test_s3vectors_has_no_database_costs():
    p = fo.pricing_for("eu-central-1")
    out = fo.once_costs(
        fo.build_scenarios()["new"], fo.Workload(), fo.Infra(backend="s3vectors"), p
    )
    assert out["data_api"] == out["aurora_io"] == out["aurora_acu"] == 0
    assert out["s3_vectors"] > 0
    assert fo.fixed_month_costs(fo.Infra(backend="s3vectors"), p)["secrets"] == 0


# --------------------------------------------------------------- Lambda, Data API
@pytest.mark.parametrize("region", ["us-east-1", "eu-central-1"])
def test_lambda_cost_is_gb_seconds_times_rate(region):
    p = fo.pricing_for(region)
    infra = fo.Infra(backend="s3vectors")
    sc = fo.build_scenarios()["new"]
    out = fo.once_costs(sc, fo.Workload(), infra, p)
    ai_gbs = infra.ai_ms / 1000 * infra.ai_memory_mb / 1024
    assert out["lambda_ai"] == pytest.approx(
        ai_gbs * p.lambda_x86_gbs + p.lambda_req_per_m / 1e6
    )
    gw_gbs = (infra.gw_binary_ms + infra.gw_final_ms) / 1000 * infra.gw_memory_mb / 1024
    assert out["lambda_gateway"] == pytest.approx(
        gw_gbs * p.lambda_arm_gbs + 2 * p.lambda_req_per_m / 1e6
    )
    assert p.lambda_arm_gbs < p.lambda_x86_gbs
    arm = fo.once_costs(sc, fo.Workload(), replace(infra, ai_arch="arm64"), p)
    assert arm["lambda_ai"] < out["lambda_ai"]


def test_data_api_is_billed_in_32_kb_units():
    assert fo.data_api_units(1) == 1
    assert fo.data_api_units(32 * 1024) == 1
    assert fo.data_api_units(32 * 1024 + 1) == 2
    assert fo.data_api_units(35 * 1024) == 2  # the pricing page example: 35 KB -> 2
    p = fo.pricing_for("eu-central-1")
    sc = fo.build_scenarios()["new"]
    base = fo.Infra()
    assert fo.vector_request_bytes(base) < 32 * 1024
    assert fo.data_api_billed_requests(sc, base, p) == sc.data_api
    wide = replace(base, embedding_dims=4096)  # ~49 KB literal
    assert fo.data_api_billed_requests(sc, wide, p) == sc.data_api + sc.data_api_vector
    cost = fo.once_costs(sc, fo.Workload(), base, p)["data_api"]
    assert cost == pytest.approx(7 * 0.42 / 1e6)


@pytest.mark.parametrize("backend", fo.BACKENDS)
def test_cost_grows_with_ai_worker_memory(backend):
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    totals = [
        sum(fo.per_file_once(wl, fo.Infra(backend=backend, ai_memory_mb=m), p).values())
        for m in fo.SWEEP_MEMORY
    ]
    assert totals == sorted(totals) and totals[0] < totals[-1]


def test_s3_ai_gets_follow_the_8_mib_threshold():
    assert fo.s3_ai_gets(2.5) == 1
    assert fo.s3_ai_gets(20.0) == 3


# --------------------------------------------------------------- closed forms
@pytest.mark.parametrize("region", ["us-east-1", "eu-central-1"])
@pytest.mark.parametrize("backend", fo.AURORA_BACKENDS)
@pytest.mark.parametrize("months", [1, 6, 24])
def test_simulation_matches_closed_form(region, backend, months):
    p = flat(fo.pricing_for(region))
    wl = fo.Workload()
    infra = fo.Infra(backend=backend)
    cf = fo.closed_form(wl, infra, p)
    volume = 20_000.0
    ledger = fo.simulate([volume] + [0.0] * (months - 1), wl, infra, p)
    expected = volume * (months * cf["s"] - cf["i"]) - months * cf["F"]
    assert ledger[-1]["cum"] == pytest.approx(expected, rel=1e-9)
    pb = fo.payback_months(fo.simulate([volume] + [0.0] * 119, wl, infra, p))
    assert pb == pytest.approx(fo.payback_closed_form(volume, cf), rel=1e-9)


def test_closed_form_thresholds_match_the_search():
    p = flat(fo.pricing_for("eu-central-1"))
    wl = fo.Workload()
    infra = fo.Infra(backend="aurora_min")
    cf = fo.closed_form(wl, infra, p)
    assert fo.static_viability_volume(wl, infra, p) == pytest.approx(
        cf["V_min"], rel=1e-6
    )
    assert fo.static_breakeven_volume(12, wl, infra, p) == pytest.approx(
        cf["V_A"][12], rel=1e-6
    )


def test_threshold_search_handles_non_monotonic_s3vectors():
    """S3 Vectors query cost grows with the index; the first root is returned."""
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    infra = fo.Infra(backend="s3vectors")
    v = fo.continuous_breakeven_monthly(12, wl, infra, p)
    assert 0 < v < math.inf
    assert fo.simulate([v * 1.01] * 12, wl, infra, p)[-1]["cum"] >= 0
    assert fo.simulate([v * 0.99] * 12, wl, infra, p)[-1]["cum"] < 0


# --------------------------------------------------------------- prices
def test_region_price_sets():
    us = fo.pricing_for("us-east-1")
    eu = fo.pricing_for("eu-central-1")
    assert us.s3_tiers[0][1] == 0.023 and eu.s3_tiers[0][1] == 0.0245
    assert eu.data_api_per_m == 0.42 and us.data_api_per_m == 0.35
    assert eu.proxy_acu_hour == 0.018 and us.proxy_acu_hour == 0.015
    assert eu.aurora_acu_hour == 0.14 and us.aurora_acu_hour == 0.12
    assert eu.lambda_x86_gbs == us.lambda_x86_gbs == 0.0000166667
    assert eu.logs_ingest_gb == 0.63 and us.logs_ingest_gb == 0.50
    assert eu.vpce_hour == 0.012 and us.vpce_hour == 0.01
    assert fo.PRICING_DATE == "2026-12-18"
    assert fo.DEFAULT_REGION == "eu-central-1"
    with pytest.raises(ValueError):
        fo.pricing_for("eu-west-1")


def test_strong_reads_double_the_read_cost():
    weak = fo.pricing_for("eu-central-1")
    strong = fo.pricing_for("eu-central-1", strong_reads=True)
    assert strong.ddb_read == pytest.approx(2 * weak.ddb_read)


def test_local_medians_match_the_eval_tables():
    tables = REPO / "results" / "eval_meta" / "A" / "tables"
    if not tables.exists():
        pytest.skip("results/eval_meta not present")
    with (tables / "stage_times_all_seeds.csv").open(encoding="utf-8") as fh:
        stages = {r["stage"]: float(r["mediana"]) for r in csv.DictReader(fh)}
    with (tables / "ai_times_all_seeds.csv").open(encoding="utf-8") as fh:
        ai = {r[""]: r for r in csv.DictReader(fh)}["50%"]
    for stage in ("chunk", "full_hash", "upload", "retire"):
        assert fo.LOCAL_MEDIANS_MS[stage] == pytest.approx(stages[stage])
    for col in ("score", "embed", "resolve"):
        assert fo.LOCAL_MEDIANS_MS[col] == pytest.approx(float(ai[f"{col}_ms"]))


# --------------------------------------------------------------- storage, Z
def test_substitution_size_ratio():
    base = fo.Workload(x_semantic=0.1, y_full=0.1, z_substituted=0.2)
    assert base.r_storage == pytest.approx(0.4)
    bigger = replace(base, z_size_ratio=2.0)
    assert bigger.r_storage == pytest.approx(0.3)
    p = fo.pricing_for("us-east-1")
    led = fo.simulate([100.0], bigger, fo.Infra(), p)
    assert led[0]["tool_payload_gb"] == pytest.approx(100.0 * (0.6 + 0.2 * 0.5))


def test_fixed_costs_make_a_tiny_dataset_unprofitable():
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    for b in fo.BACKENDS:
        assert fo.static_viability_volume(wl, fo.Infra(backend=b), p) > 0


# --------------------------------------------------------------- eval inputs
def test_load_eval_inputs_pools_runs(tmp_path):
    def write(name, files, x, y, z, mb, ratio, replaced):
        folder = tmp_path / name
        folder.mkdir()
        path = folder / "summary.json"
        path.write_text(
            json.dumps(
                {
                    "finops_inputs": {
                        "files": files,
                        "x_semantic": x,
                        "y_full": y,
                        "z_substituted": z,
                        "avg_file_mb": mb,
                        "z_size_ratio": ratio,
                        "replaced_files": replaced,
                    }
                }
            ),
            encoding="utf-8",
        )
        return str(path)

    a = write("run1", 100, 0.1, 0.2, 0.0, 1.0, 1.0, 0)
    b = write("run2", 300, 0.3, 0.1, 0.1, 2.0, 1.5, 30)
    out = fo.load_eval_inputs([a, b])
    assert out["files"] == 400
    assert out["x_semantic"] == pytest.approx((10 + 90) / 400)
    assert out["y_full"] == pytest.approx((20 + 30) / 400)
    assert out["z_substituted"] == pytest.approx(30 / 400)
    assert out["avg_file_mb"] == pytest.approx((100 + 600) / 400)
    assert out["z_size_ratio"] == pytest.approx(1.5)
    assert out["source"].startswith("zmierzone")


# --------------------------------------------------------------- sweeps
def test_sweeps_produce_rows():
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    infra = fo.Infra()
    mem = fo.sweep_memory_rows(wl, infra, p, 1000.0, 100.0)
    assert {r["ai_memory_mb"] for r in mem} == set(fo.SWEEP_MEMORY)
    assert len(mem) == len(fo.SWEEP_MEMORY) * len(fo.BACKENDS)
    per1000 = fo.cost_per_1000_rows(wl, infra, p, 1000.0)
    assert [r["backend"] for r in per1000] == list(fo.BACKENDS)
    for r in per1000:
        parts = sum(r[c] for c in fo.COST_CATEGORIES)
        assert parts == pytest.approx(r["total_tool"], abs=1e-6)
    assumptions = fo.sweep_assumption_rows(wl, infra, p, 1000.0, 100.0)
    proxy8 = [
        r
        for r in assumptions
        if r["parameter"] == "proxy_min_billed_acu" and r["backend"] == "aurora_proxy"
    ]
    assert proxy8[1]["fixed_month"] > proxy8[0]["fixed_month"]


def test_duration_sweep_scales_the_local_medians():
    """ai_ms and gw_binary_ms rows: local medians (a lower bound) x1, x2, x4."""
    sweep = dict(fo.ASSUMPTION_SWEEP)
    assert sweep["ai_ms"] == pytest.approx(tuple(fo.AI_MS_LOCAL * k for k in (1, 2, 4)))
    assert fo.Infra().ai_ms == pytest.approx(242.2975)
    chunk = fo.LOCAL_MEDIANS_MS["chunk"]
    assert sweep["gw_binary_ms"] == pytest.approx((chunk, 2 * chunk, 4 * chunk))
    assert sweep["ingest_files_per_hour"] == (1800.0, 3600.0, 7200.0)
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    rows = [
        r
        for r in fo.sweep_assumption_rows(wl, fo.Infra(), p, 1000.0, 100.0)
        if r["parameter"] == "ai_ms" and r["backend"] == "s3vectors"
    ]
    assert len(rows) == 3
    costs = [r["tool_per_1000"] for r in rows]
    # doubling ai_ms adds exactly one more ai-worker-fn GB-s share per similar/new file
    ai_share = 1 - wl.y_full
    extra = ai_share * fo.AI_MS_LOCAL / 1000 * 3008 / 1024 * p.lambda_x86_gbs * 1000
    assert costs[1] - costs[0] == pytest.approx(extra, abs=1e-7)
    assert costs[2] - costs[0] == pytest.approx(3 * extra, abs=1e-7)
    paybacks = [float(r["T_A_months"]) for r in rows]
    assert paybacks == sorted(paybacks)


def test_fewer_files_per_hour_cost_more_aurora_acu():
    p = fo.pricing_for("eu-central-1")
    sc = fo.build_scenarios()["new"]
    acu = [
        fo.once_costs(sc, fo.Workload(), fo.Infra(ingest_files_per_hour=f), p)[
            "aurora_acu"
        ]
        for f in (1800.0, 3600.0, 7200.0)
    ]
    assert acu[0] == pytest.approx(2 * acu[1]) and acu[2] == pytest.approx(acu[1] / 2)
    assert acu[1] == pytest.approx(0.14 / 3600)


# Headline numbers quoted in raport_finops.md and the thesis (eu-central-1, scenario).
HEADLINE_PER_1000 = {
    "aurora_pause": 0.064867,
    "aurora_min": 0.050284,
    "aurora_proxy": 0.049968,
    "s3vectors": 0.048376,
}


def test_headline_numbers_are_pinned():
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    rows = {r["backend"]: r for r in fo.cost_per_1000_rows(wl, fo.Infra(), p, 1000.0)}
    for b, value in HEADLINE_PER_1000.items():
        assert round(rows[b]["total_tool"], 6) == value, b
    pause = fo.Infra(backend="aurora_pause")
    s3v = fo.Infra(backend="s3vectors")
    led = lambda inf: fo.simulate([1000.0] + [0.0] * 119, wl, inf, p)  # noqa: E731
    assert round(fo.payback_months(led(pause)), 2) == 2.15
    assert round(fo.payback_months(led(s3v)), 2) == 1.49
    assert round(fo.static_viability_volume(wl, pause, p), 2) == 63.16
    assert round(fo.static_viability_volume(wl, s3v, p), 2) == 29.87
    fixed = {
        b: round(sum(fo.fixed_month_costs(fo.Infra(backend=b), p).values()), 4)
        for b in fo.BACKENDS
    }
    assert fixed == {
        "aurora_pause": 0.7639,
        "aurora_min": 51.8639,
        "aurora_proxy": 93.4739,
        "s3vectors": 0.3639,
    }
