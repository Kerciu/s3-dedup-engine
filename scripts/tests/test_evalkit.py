"""Unit tests of the evaluation logic on synthetic gateway events."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import evalkit as ek  # noqa: E402


def item(name: str, cohort: str, group: str, sha: str = "") -> ek.ManifestItem:
    """Builds a manifest entry with a fake digest unique per file by default."""
    source = "queries" if cohort in ("augmented", "distractor") else "refs"
    phase = {"ref": "refs", "exact_dup": "dups"}.get(cohort, "queries")
    return ek.ManifestItem(
        name, cohort, group, source, name, phase, sha or f"sha-{name}", 1000
    )


@pytest.fixture()
def manifest() -> dict[str, ek.ManifestItem]:
    """Two references (one with an exact copy and two queries) and a distractor."""
    entries = [
        item("R1.jpg", "ref", "R1", sha="sha-R1"),
        item("R1_dup.jpg", "exact_dup", "R1", sha="sha-R1"),
        item("R2.jpg", "ref", "R2"),
        item("Q1.jpg", "augmented", "R1"),
        item("Q2.jpg", "augmented", "R1"),
        item("Q9.jpg", "distractor", "Q9"),
    ]
    return {entry.file_name: entry for entry in entries}


def ev(name: str, outcome: str, existing: str = "", **extra) -> dict:
    """Builds one ``events.jsonl`` record."""
    record = {"file": name, "outcome": outcome, "size_bytes": 1000}
    if existing:
        record["existing_image_key"] = existing
    record.update(extra)
    return record


def labels(rows: list[ek.LabeledEvent]) -> dict[str, str]:
    return {row.file: row.label for row in rows}


# ---------------------------------------------------------------- E3, E4
def test_original_then_copy_is_hash_true_positive(manifest):
    rows = ek.label_events(
        [ev("R1.jpg", "inserted"), ev("R1_dup.jpg", "hash_duplicate")], manifest
    )
    assert labels(rows) == {"R1.jpg": "TN", "R1_dup.jpg": "TP_dedup"}
    assert rows[1].representative == "R1.jpg"
    assert rows[1].group_present is True


def test_copy_before_original_is_not_an_error(manifest):
    rows = ek.label_events(
        [ev("R1_dup.jpg", "inserted"), ev("R1.jpg", "hash_duplicate")], manifest
    )
    assert labels(rows) == {"R1_dup.jpg": "TN", "R1.jpg": "TP_dedup"}
    assert rows[1].representative == "R1_dup.jpg"


def test_query_matched_to_exact_copy_counts_for_its_group(manifest):
    rows = ek.label_events(
        [
            ev("R1_dup.jpg", "inserted"),
            ev("Q1.jpg", "semantic_duplicate", "R1_dup.jpg", semantic_distance=0.2),
        ],
        manifest,
    )
    assert labels(rows)["Q1.jpg"] == "TP_dedup"
    assert rows[1].representative_group == "R1"


def test_chain_of_two_substitutions(manifest):
    rows = ek.label_events(
        [
            ev("R1.jpg", "inserted"),
            ev("Q1.jpg", "replaced", "R1.jpg"),
            ev("Q2.jpg", "replaced", "Q1.jpg"),
            # R1 was retired; its exact copy now meets the newest representative.
            ev("R1_dup.jpg", "semantic_duplicate", "Q2.jpg"),
        ],
        manifest,
    )
    assert labels(rows) == {
        "R1.jpg": "TN",
        "Q1.jpg": "TP_substitute",
        "Q2.jpg": "TP_substitute",
        "R1_dup.jpg": "TP_dedup",
    }
    assert all(row.group_present for row in rows[1:])


def test_distractor_matched_to_reference_is_false_positive(manifest):
    rows = ek.label_events(
        [ev("R2.jpg", "inserted"), ev("Q9.jpg", "semantic_duplicate", "R2.jpg")],
        manifest,
    )
    assert labels(rows)["Q9.jpg"] == "FP_dedup"
    assert rows[1].group_present is False


def test_distractor_substitution_is_false_positive(manifest):
    rows = ek.label_events(
        [ev("R2.jpg", "inserted"), ev("Q9.jpg", "replaced", "R2.jpg")], manifest
    )
    assert labels(rows)["Q9.jpg"] == "FP_substitute"


def test_two_references_deduplicated_against_each_other(manifest):
    rows = ek.label_events(
        [ev("R1.jpg", "inserted"), ev("R2.jpg", "semantic_duplicate", "R1.jpg")],
        manifest,
    )
    assert labels(rows)["R2.jpg"] == "FP_dedup"


def test_insert_with_group_already_stored_is_false_negative(manifest):
    rows = ek.label_events(
        [ev("R1.jpg", "inserted"), ev("Q1.jpg", "inserted")], manifest
    )
    assert labels(rows) == {"R1.jpg": "TN", "Q1.jpg": "FN"}


def test_failed_and_unknown_files(manifest):
    rows = ek.label_events(
        [ev("R1.jpg", "failed", error="boom"), ev("unknown.jpg", "inserted")], manifest
    )
    assert labels(rows) == {"R1.jpg": "failed"}


def test_hash_duplicate_uses_files_from_previous_batches(manifest):
    rows = ek.label_events(
        [ev("R1_dup.jpg", "hash_duplicate")], manifest, prior_stored=["R1.jpg"]
    )
    assert labels(rows)["R1_dup.jpg"] == "TP_dedup"
    assert rows[0].rep_resolved is True


def test_hash_duplicate_without_stored_twin_falls_back_to_manifest(manifest):
    rows = ek.label_events([ev("R1_dup.jpg", "hash_duplicate")], manifest)
    assert rows[0].label == "TP_dedup"
    assert rows[0].rep_resolved is False


def test_matrix_and_system_rates(manifest):
    rows = ek.label_events(
        [
            ev("R1.jpg", "inserted"),
            ev("R2.jpg", "inserted"),
            ev("R1_dup.jpg", "hash_duplicate"),
            ev("Q1.jpg", "semantic_duplicate", "R1.jpg"),
            ev("Q2.jpg", "inserted"),
            ev("Q9.jpg", "semantic_duplicate", "R2.jpg"),
        ],
        manifest,
    )
    matrix = ek.label_matrix(rows)
    assert matrix["augmented"]["TP_dedup"] == 1
    assert matrix["augmented"]["FN"] == 1
    assert matrix["distractor"]["FP_dedup"] == 1
    rates = ek.system_rates(rows)
    assert rates["counts"]["positives"] == 3  # R1_dup, Q1, Q2
    assert rates["tpr"]["k"] == 2
    assert rates["counts"]["negatives"] == 3  # R1, R2, Q9
    assert rates["fpr"]["k"] == 1


def test_semantic_distance_semantics():
    assert ek.semantic_distance({"outcome": "semantic_duplicate"}) == 0.0
    assert ek.semantic_distance({"outcome": "inserted", "semantic_distance": 1.0}) == 1
    assert math.isnan(ek.semantic_distance({"outcome": "hash_duplicate"}))


def test_stage_durations_ignore_other_stages():
    durations = ek.stage_durations(
        {
            "stages": [
                {"name": "legacy_stage", "duration_ms": 5},
                {"name": "chunk", "duration_ms": 1.5},
                {"name": "similarity", "duration_ms": 40},
            ]
        }
    )
    assert durations["chunk_ms"] == 1.5
    assert durations["similarity_ms"] == 40
    assert math.isnan(durations["upload_ms"])
    assert "legacy_stage_ms" not in durations


# ---------------------------------------------------------------- E5
def test_aggregate_two_batches_recomputes_derived_metrics():
    first = {
        "total_processed_count": 10,
        "total_processed_bytes": 10 * 1024 * 1024,
        "full_hash_duplicate_count": 2,
        "semantic_duplicate_count": 1,
        "failed_count": 0,
        "failed_bytes": 0,
        "bytes_not_uploaded": 3 * 1024 * 1024,
        "bytes_removed_from_bucket": 0,
        "elapsed_seconds": 5.0,
        "images_per_second": 2.0,
        "ai_bypass_rate_percent": 20.0,
    }
    second = {
        "total_processed_count": 30,
        "total_processed_bytes": 30 * 1024 * 1024,
        "full_hash_duplicate_count": 2,
        "semantic_duplicate_count": 3,
        "failed_count": 2,
        "failed_bytes": 2 * 1024 * 1024,
        "bytes_not_uploaded": 5 * 1024 * 1024,
        "bytes_removed_from_bucket": 1024 * 1024,
        "elapsed_seconds": 15.0,
        "images_per_second": 2.0,
        "ai_bypass_rate_percent": 7.14,
    }
    agg = ek.aggregate_snapshots([first, second])
    assert agg["total_processed_count"] == 40
    assert agg["elapsed_seconds"] == 20.0
    assert agg["images_per_second"] == pytest.approx(2.0)  # 40 / 20, not 2 + 2
    assert agg["megabytes_per_second"] == pytest.approx(2.0)
    assert agg["ai_bypass_rate_percent"] == pytest.approx(4 / 38 * 100)
    assert agg["bytes_not_uploaded_percent"] == pytest.approx(8 / 38 * 100)
    assert agg["estimated_monthly_savings_usd"] == pytest.approx(9 / 1024 * 0.023)
    assert agg["batches"] == 2


# ---------------------------------------------------------------- E1, E2
def write_truth(path: Path, rows: list[str], header: bool) -> None:
    lines = (["query_id,reference_id"] if header else []) + rows
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("header", [True, False])
def test_ground_truth_header_and_empty_refs(tmp_path, header):
    path = tmp_path / "gt.csv"
    write_truth(path, ["Q00001,R000001", "Q00002,", "Q00005,R000003"], header)
    truth = ek.load_ground_truth(path)
    assert truth == {"Q00001": "R000001", "Q00005": "R000003"}
    assert ek.ground_truth_range(truth) == ("Q00001", "Q00005")


def synthetic_archives():
    refs = [f"refs/R{i:06d}.jpg" for i in range(200)]
    queries = [f"Q{i:05d}.jpg" for i in range(0, 120)]
    truth = {f"Q{i:05d}": f"R{i:06d}" for i in range(10, 110, 2)}  # 50 positives
    truth.update({f"Q{i:05d}": f"R{500000 + i:06d}" for i in range(11, 31, 2)})
    return refs, queries, truth


def test_build_sample_keeps_originals_and_range():
    refs, queries, truth = synthetic_archives()
    cfg = ek.SampleConfig(
        n_pos=20, n_ref_extra=30, n_distract=15, dup_fraction=0.2, seed=7
    )
    sample = ek.build_sample(refs, queries, truth, cfg)
    counts = sample.counts()
    assert counts == {"ref": 50, "exact_dup": 10, "augmented": 20, "distractor": 15}
    ref_groups = {i.group for i in sample.items if i.cohort == "ref"}
    for entry in sample.items:
        if entry.cohort == "augmented":
            assert entry.group in ref_groups
            assert truth[ek.stem(entry.file_name)] == entry.group
        if entry.cohort == "distractor":
            q = ek.stem(entry.file_name)
            assert q not in truth
            assert sample.truth_range[0] <= q <= sample.truth_range[1]
    # queries whose reference is outside the archive are never positives
    assert sample.candidate_queries == 50
    assert all(
        entry.member.startswith("refs/")
        for entry in sample.items
        if entry.source == "refs"
    )


def test_build_sample_is_deterministic_and_seed_dependent():
    refs, queries, truth = synthetic_archives()
    cfg = ek.SampleConfig(n_pos=20, n_ref_extra=30, n_distract=15, seed=7)
    first = [i.file_name for i in ek.build_sample(refs, queries, truth, cfg).items]
    again = [i.file_name for i in ek.build_sample(refs, queries, truth, cfg).items]
    other = ek.SampleConfig(n_pos=20, n_ref_extra=30, n_distract=15, seed=11)
    third = [i.file_name for i in ek.build_sample(refs, queries, truth, other).items]
    assert first == again
    assert first != third


def test_build_sample_rejects_too_many_positives():
    refs, queries, truth = synthetic_archives()
    with pytest.raises(ValueError):
        ek.build_sample(refs, queries, truth, ek.SampleConfig(n_pos=51))


def test_phase_order_mode_a_and_b():
    refs, queries, truth = synthetic_archives()
    cfg = ek.SampleConfig(n_pos=10, n_ref_extra=10, n_distract=5, seed=3)
    sample = ek.build_sample(refs, queries, truth, cfg)
    phases = ek.phase_order(sample.items, 3, "A")
    assert [name for name, _ in phases] == ["refs", "dups", "queries"]
    assert {i.cohort for i in phases[2][1]} == {"augmented", "distractor"}
    mixed = ek.phase_order(sample.items, 3, "B")
    assert len(mixed) == 1 and len(mixed[0][1]) == len(sample.items)
    assert ek.batches(list(range(5)), 2) == [[0, 1], [2, 3], [4]]
    assert ek.batches(list(range(5)), 0) == [[0, 1, 2, 3, 4]]


def test_manifest_round_trip(tmp_path):
    entries = [item("R1.jpg", "ref", "R1"), item("R1_dup.jpg", "exact_dup", "R1")]
    path = tmp_path / "manifest.csv"
    ek.write_manifest(path, entries)
    assert ek.read_manifest(path) == entries


# ---------------------------------------------------------------- E8
def test_read_jsonl_only_new_complete_lines(tmp_path):
    path = tmp_path / "ai-events.jsonl"
    path.write_text('{"image_key":"a"}\n{"image_key":"b"}\n', encoding="utf-8")
    start = ek.count_lines(path)
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"image_key":"c","embed_ms":12.5}\n{"image_key":"partial"')
    rows = ek.read_jsonl(path, start)
    assert [r["image_key"] for r in rows] == ["c"]
    assert ek.ai_events_by_key(rows)["c"]["embed_ms"] == 12.5


# ---------------------------------------------------------------- rates
def test_wilson_interval_reference_values():
    low, high = ek.wilson_interval(0, 200)
    assert low == 0.0
    assert high == pytest.approx(0.01884, abs=1e-4)
    low, high = ek.wilson_interval(50, 100)
    assert (low, high) == pytest.approx((0.4038, 0.5962), abs=1e-4)


def test_roc_auc_and_threshold_helpers():
    pos = [0.1, 0.2, 0.3]
    neg = [0.25, 0.8, 0.9]
    assert ek.roc_auc(pos, neg) == pytest.approx(8 / 9)
    assert ek.roc_auc([0.5], [0.5]) == 0.5
    grid = ek.threshold_grid(0.0, 1.0, 0.1)
    assert grid[3] == 0.3 and len(grid) == 11
    assert ek.max_threshold_for_fpr(neg, 0.0, grid) == pytest.approx(0.2)
    rows = ek.sweep(pos, neg, [0.25])
    assert rows[0]["tp"] == 2 and rows[0]["fp"] == 1
    at = ek.tpr_fpr_at(pos, neg, 0.6)
    assert at["tpr"]["value"] == 1.0 and at["fpr"]["value"] == pytest.approx(1 / 3)
    curve = ek.roc_curve(pos, neg)
    assert curve[-1][1:] == (1.0, 1.0)


def test_compact_roc_keeps_corners_only():
    pos = [0.1, 0.2, 0.3, 0.35]
    neg = [0.5, 0.6, 0.7, 0.8, 0.9]
    curve = ek.roc_curve(pos, neg)
    # vertical run to TPR = 1 at FPR = 0, then a horizontal run to FPR = 1
    assert [(f, t) for _, f, t in curve] == [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0)]
    full = [(0, 0.0, 0.0), (1, 0.0, 0.5), (2, 0.5, 0.5), (3, 0.5, 1.0), (4, 1.0, 1.0)]
    assert ek.compact_roc(full) == full  # every point is a corner


def test_finops_inputs_from_rows():
    rows = [
        {"outcome": "inserted", "size_bytes": 2 * 1024 * 1024},
        {"outcome": "hash_duplicate", "size_bytes": 2 * 1024 * 1024},
        {"outcome": "semantic_duplicate", "size_bytes": 1024 * 1024},
        {
            "outcome": "replaced",
            "size_bytes": 3 * 1024 * 1024,
            "retire_bytes": 2 * 1024 * 1024,
        },
        {"outcome": "failed", "size_bytes": 99},
    ]
    out = ek.finops_inputs(rows)
    assert (
        out["x_semantic"] == 0.25
        and out["y_full"] == 0.25
        and out["z_substituted"] == 0.25
    )
    assert out["avg_file_mb"] == pytest.approx(2.0)
    assert out["z_size_ratio"] == pytest.approx(1.5)


def test_describe_percentiles():
    stats = ek.describe([1, 2, 3, 4, 5])
    assert stats["median"] == 3 and stats["p90"] == pytest.approx(4.6)


# ---------------------------------------------------------------- X1, X2
# Five photos in three groups; c1 is alone and a2 lies closer to c1 than to a1.
NB_GROUPS = ["A", "A", "B", "B", "C"]
NB_DIST = [
    # a1    a2    b1    b2    c1
    [0.0, 0.2, 0.5, 0.9, 0.8],
    [0.2, 0.0, 0.7, 0.9, 0.1],
    [0.5, 0.7, 0.0, 0.4, 0.9],
    [0.9, 0.9, 0.4, 0.0, 0.95],
    [0.8, 0.1, 0.9, 0.95, 0.0],
]


def nb_example():
    return ek.nearest_by_group(NB_DIST, NB_GROUPS)


def test_nearest_by_group_splits_own_and_other_groups():
    nb = nb_example()
    assert nb.d_other == (0.5, 0.1, 0.5, 0.9, 0.1)
    assert nb.d_own == (0.2, 0.2, 0.4, 0.4, math.inf)
    assert nb.nn_same == (True, False, True, True, False)
    assert nb.d_nn == (0.2, 0.1, 0.4, 0.4, 0.1)


def test_nearest_by_group_rejects_a_non_square_matrix():
    with pytest.raises(ValueError):
        ek.nearest_by_group([[0.0, 1.0]], ["A", "B"])


def test_nn_indicators_at_threshold():
    ind = ek.nn_indicators(nb_example(), 0.35)
    assert ind["new_false"] == [0, 1, 0, 0, 1]
    assert ind["cat_correct"] == [1, 0, 0, 0, -1]
    assert ind["cat_wrong"] == [0, 1, 0, 0, -1]


def test_group_bootstrap_rate_is_degenerate_when_groups_agree():
    # every group has rate 1/2, so every resampled catalog has rate 1/2
    out = ek.group_bootstrap_rate([1, 0, 0, 1, 1, 0], ["A", "A", "B", "B", "C", "C"])
    assert (out["k"], out["n"], out["value"]) == (3, 6, 0.5)
    assert out["ci_low"] == pytest.approx(0.5) and out["ci_high"] == pytest.approx(0.5)


def test_group_bootstrap_rate_skips_marked_items_and_brackets_value():
    groups = ["A", "A", "B", "B", "C", "D"]
    out = ek.group_bootstrap_rate([1, 1, 0, 0, -1, 1], groups, reps=500, seed=1)
    assert (out["k"], out["n"]) == (3, 5)
    assert out["ci_low"] <= out["value"] <= out["ci_high"]
    assert out["ci_low"] < out["ci_high"]


def nb_pairs():
    rows = []
    for i in range(5):
        for j in range(i + 1, 5):
            label = int(NB_GROUPS[i] == NB_GROUPS[j])
            rows.append((NB_GROUPS[i], NB_GROUPS[j], label, NB_DIST[i][j]))
    return rows


def test_pair_group_bootstrap_point_estimates_match_tpr_fpr_at():
    pairs = nb_pairs()
    pos = [d for _, _, lab, d in pairs if lab]
    neg = [d for _, _, lab, d in pairs if not lab]
    rows = ek.pair_group_bootstrap(pairs, [0.3, 0.6], reps=300)
    for row in rows:
        ref = ek.tpr_fpr_at(pos, neg, row["threshold"])
        assert row["tpr"] == pytest.approx(ref["tpr"]["value"])
        assert row["fpr"] == pytest.approx(ref["fpr"]["value"])
        assert row["fpr_boot_low"] <= row["fpr"] <= row["fpr_boot_high"]


def test_pair_group_bootstrap_rejects_mislabelled_pairs():
    with pytest.raises(ValueError):
        ek.pair_group_bootstrap([("A", "B", 1, 0.1)], [0.5])
    with pytest.raises(ValueError):
        ek.pair_group_bootstrap([("A", "A", 0, 0.1)], [0.5])


def test_group_kfold_balances_sizes_and_keeps_groups_whole():
    groups = ["a"] * 5 + ["b"] * 4 + ["c"] * 3 + ["d"] * 2 + ["e", "f"]
    assert ek.group_kfold(groups, k=3) == {
        "a": 0,
        "b": 1,
        "c": 2,
        "d": 2,
        "e": 1,
        "f": 0,
    }
    with pytest.raises(ValueError):
        ek.group_kfold(["a", "b"], k=3)


def test_cv_pair_rule_chooses_on_train_and_scores_on_test():
    pairs = [
        ("A", "A", 1, 0.2),
        ("B", "B", 1, 0.3),
        ("C", "C", 1, 0.25),
        ("D", "D", 1, 0.5),
        ("A", "B", 0, 0.4),
        ("C", "D", 0, 0.6),
        ("A", "C", 0, 0.1),  # straddles the folds: used by neither side
    ]
    fold_of = {"A": 0, "B": 0, "C": 1, "D": 1}
    out = ek.cv_pair_rule(pairs, fold_of, ek.threshold_grid(0.1, 0.7, 0.1), 0.0)
    assert [f["threshold"] for f in out["folds"]] == [0.5, 0.3]
    assert (out["pooled_test_tpr"]["k"], out["pooled_test_tpr"]["n"]) == (3, 4)
    assert (out["pooled_test_fpr"]["k"], out["pooled_test_fpr"]["n"]) == (1, 2)
    assert (out["threshold_min"], out["threshold_max"]) == (0.3, 0.5)


def test_cv_nn_rule_chooses_on_train_items_and_scores_held_out_items():
    fold_of = {"A": 0, "B": 1, "C": 1}
    out = ek.cv_nn_rule(nb_example(), fold_of, ek.threshold_grid(0.1, 1.0, 0.1), 0.5)
    assert [f["threshold"] for f in out["folds"]] == [0.4, 0.4]
    assert (out["pooled_test_new_false"]["k"], out["pooled_test_new_false"]["n"]) == (
        2,
        5,
    )
    assert (
        out["pooled_test_cat_correct"]["k"],
        out["pooled_test_cat_correct"]["n"],
    ) == (3, 4)
    assert out["pooled_test_cat_wrong"]["k"] == 1


# ---------------------------------------------------------------- K3 (E4)
def test_hash_duplicate_representative_comes_from_existing_s3_key(manifest):
    # the logged key wins over the SHA-256 match (here it names R2)
    rows = ek.label_events(
        [
            ev("R1.jpg", "inserted"),
            ev("R2.jpg", "inserted"),
            ev("R1_dup.jpg", "hash_duplicate", existing_s3_key="payloads/R2.jpg"),
        ],
        manifest,
    )
    assert rows[2].representative == "R2.jpg"
    assert rows[2].label == "FP_dedup"
    assert rows[2].rep_resolved is True


def test_hash_duplicate_with_unknown_key_falls_back_to_sha(manifest):
    rows = ek.label_events(
        [
            ev("R1.jpg", "inserted"),
            ev("R1_dup.jpg", "hash_duplicate", existing_s3_key="payloads/gone.jpg"),
        ],
        manifest,
    )
    assert rows[1].representative == "R1.jpg"
    assert rows[1].label == "TP_dedup"
