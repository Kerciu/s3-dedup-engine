"""Tests of the FinOps model (F6): closed forms, regression to the report, F1-F4."""

from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import finops as fo  # noqa: E402


def flat(p: fo.Pricing) -> fo.Pricing:
    """Single S3 tier, so the closed forms apply exactly."""
    return replace(p, s3_tiers=((math.inf, p.s3_tiers[0][1]),))


@pytest.mark.parametrize("region", ["us-east-1", "eu-central-1"])
@pytest.mark.parametrize("volume", [10.0, 1000.0])
@pytest.mark.parametrize("months", [1, 6, 24])
def test_simulation_matches_closed_form_for_local(region, volume, months):
    p = flat(fo.pricing_for(region))
    wl = fo.Workload()
    infra = fo.Infra(backend="local")
    cf = fo.closed_form(wl, infra, p)
    ledger = fo.simulate([volume] + [0.0] * (months - 1), wl, infra, p)
    assert ledger[-1]["cum"] == pytest.approx(
        volume * (months * cf["s"] - cf["i"]), rel=1e-9
    )
    assert fo.payback_months(
        fo.simulate([volume] + [0.0] * 23, wl, infra, p)
    ) == pytest.approx(cf["T_A"], rel=1e-9)


def test_closed_form_with_fixed_cost():
    p = flat(fo.pricing_for("us-east-1"))
    wl = fo.Workload()
    infra = fo.Infra(backend="local", local_fixed_month=10.0)
    cf = fo.closed_form(wl, infra, p)
    assert fo.static_viability_volume(wl, infra, p) == pytest.approx(
        cf["V_min"], rel=1e-6
    )
    assert fo.static_breakeven_volume(12, wl, infra, p) == pytest.approx(
        cf["V_A"][12], rel=1e-6
    )


# Numbers of the October 2026 report (us-east-1, X = Y = 0.25, Z = 0, 2.5 MB,
# 1000 GB once / 100 GB per month). The task description quotes 0.62 and 1.53
# months as variant A, but in the report they are variant B; variant A gives
# 0.64 (S3 Vectors) and 1.03 (Aurora with auto-pause).
REPORT_A = {"local": 0.1144, "s3vectors": 0.64, "aurora_pause": 1.03}
REPORT_B = {
    "local": 0.11,
    "s3vectors": 0.62,
    "aurora_pause": 1.53,
    "aurora_min": 77.17,
    "rds_micro": 23.61,
}
REPORT_VMIN = {"aurora_min": 3849.56, "rds_micro": 1219.28}


@pytest.fixture(scope="module")
def us_default():
    return fo.pricing_for("us-east-1"), fo.Workload(), fo.Infra()


@pytest.mark.parametrize("backend,expected", sorted(REPORT_A.items()))
def test_report_variant_a_payback(us_default, backend, expected):
    p, wl, infra = us_default
    led = fo.simulate([1000.0] + [0.0] * 119, wl, replace(infra, backend=backend), p)
    assert round(fo.payback_months(led), 2 if expected >= 0.5 else 4) == pytest.approx(
        expected, abs=1e-9
    )


@pytest.mark.parametrize("backend,expected", sorted(REPORT_B.items()))
def test_report_variant_b_payback(us_default, backend, expected):
    p, wl, infra = us_default
    led = fo.simulate([100.0] * 120, wl, replace(infra, backend=backend), p)
    assert round(fo.payback_months(led), 2) == pytest.approx(expected)


@pytest.mark.parametrize("backend,expected", sorted(REPORT_VMIN.items()))
def test_report_minimum_volume(us_default, backend, expected):
    p, wl, infra = us_default
    assert round(
        fo.static_viability_volume(wl, replace(infra, backend=backend), p), 2
    ) == pytest.approx(expected)


def test_report_closed_form_values(us_default):
    p, wl, infra = us_default
    cf = fo.closed_form(wl, infra, p)
    assert cf["i"] == pytest.approx(0.001312, abs=5e-7)
    assert cf["s"] == pytest.approx(0.011466, abs=5e-7)
    assert cf["R_min"] == pytest.approx(0.0585, abs=5e-5)


# ------------------------------------------------------------------ F1
def test_region_price_sets():
    us = fo.pricing_for("us-east-1")
    eu = fo.pricing_for("eu-central-1")
    assert us.s3_tiers[0][1] == 0.023 and eu.s3_tiers[0][1] == 0.0245
    assert eu.s3_put_per_1k == 0.0054 and eu.ddb_wru_per_m == 0.7625
    assert eu.aurora_acu_hour == 0.14 and eu.rds_micro_hour == 0.019
    assert fo.DEFAULT_REGION == "eu-central-1"
    with pytest.raises(ValueError):
        fo.pricing_for("eu-west-1")


def test_strong_reads_double_the_read_cost():
    weak = fo.pricing_for("eu-central-1")
    strong = fo.pricing_for("eu-central-1", strong_reads=True)
    assert strong.ddb_read == pytest.approx(2 * weak.ddb_read)


# ------------------------------------------------------------------ F4
def test_substitution_size_ratio():
    base = fo.Workload(x_semantic=0.1, y_full=0.1, z_substituted=0.2)
    assert base.r_storage == pytest.approx(0.4)
    bigger = replace(base, z_size_ratio=2.0)  # new version twice the old one
    assert bigger.r_storage == pytest.approx(0.1 + 0.1 + 0.1)
    p = fo.pricing_for("us-east-1")
    led = fo.simulate([100.0], bigger, fo.Infra(), p)
    # stored payload: new files + Z * (1 - 1/ratio)
    assert led[0]["tool_payload_gb"] == pytest.approx(100.0 * (0.6 + 0.2 * 0.5))


# ------------------------------------------------------------------ F2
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
    assert out["avg_file_mb"] == pytest.approx((100 + 600) / 400)
    assert out["z_size_ratio"] == pytest.approx(1.5)
    assert out["source"].startswith("zmierzone")


# ------------------------------------------------------------------ F3
def test_sweeps_produce_rows():
    p = fo.pricing_for("eu-central-1")
    wl = fo.Workload()
    infra = fo.Infra()
    fixed = fo.sweep_fixed_rows(wl, infra, p, 1000.0, 100.0)
    assert [r["F_usd_month"] for r in fixed] == list(fo.SWEEP_LOCAL_FIXED)
    paybacks = [float(r["T_A_months"]) for r in fixed]
    assert paybacks == sorted(paybacks)  # a higher fixed cost never pays back sooner
    rows = fo.sweep_r_rows(wl, infra, p)
    backends = {r["backend"] for r in rows}
    assert set(fo.BACKENDS) <= backends and "local_F10" in backends
    assert len(rows) == len(fo.SWEEP_R) * len(backends)


# ------------------------------------------------------------------ K1
def test_ddb_reads_follow_the_three_stage_chain():
    """No FILE# read per file; only a replacement reads FILE# (retireReplaced)."""
    sc = fo.build_scenarios()
    assert sc["new"].ddb_reads == 1  # Query CHUNK#
    assert sc["exact"].ddb_reads == 2  # Query CHUNK# + GetItem CHUNK#/FULL#
    assert sc["similar"].ddb_reads == 1  # Query CHUNK#
    assert sc["substituted"].ddb_reads == 2  # Query CHUNK# + GetItem FILE#
    hit = fo.build_scenarios(similar_chunk_hit=0.5)
    assert hit["similar"].ddb_reads == pytest.approx(1.5)
    assert hit["substituted"].ddb_reads == pytest.approx(2.5)
