"""Unit tests of the pure logic of the local race experiment (no database)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aws_experiments"))

import evalkit as ek  # noqa: E402
import race_local as rl  # noqa: E402


def pair(pid: str, distance: float) -> rl.Pair:
    return rl.Pair(pid, f"q_{pid}", f"r_{pid}", (1.0,), (1.0,), 0.5, 0.4, distance)


def test_filter_by_distance_keeps_boundary_and_counts_rejected():
    pairs = [pair("a", 0.10), pair("b", 0.60), pair("c", 0.61)]
    kept, rejected = rl.filter_by_distance(pairs, 0.60)
    assert [p.pair_id for p in kept] == ["a", "b"]
    assert rejected == 1


def test_filter_by_distance_empty():
    assert rl.filter_by_distance([], 0.6) == ([], 0)


def test_cosine_distance():
    assert rl.cosine_distance([1.0, 0.0], [1.0, 0.0]) == pytest.approx(0.0)
    assert rl.cosine_distance([1.0, 0.0], [0.0, 1.0]) == pytest.approx(1.0)
    assert rl.cosine_distance([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(2.0)


@pytest.mark.parametrize(
    ("statuses", "category"),
    [
        (["inserted", "inserted"], rl.CAT_VIOLATION),
        (["inserted", "duplicate_rejected"], rl.CAT_REJECTED),
        (["duplicate_rejected", "inserted"], rl.CAT_REJECTED),
        (["replaced", "inserted"], rl.CAT_REPLACED),
        (["duplicate_rejected", "duplicate_rejected"], rl.CAT_OTHER),
        (["replaced", "replaced"], rl.CAT_OTHER),
        (["inserted"], rl.CAT_OTHER),
    ],
)
def test_classify(statuses, category):
    assert rl.classify(statuses) == category


def test_percentile():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert rl.percentile(values, 50) == 3.0
    assert rl.percentile(values, 100) == 5.0
    assert rl.percentile(values, 95) == pytest.approx(4.8)
    assert rl.percentile([7.0], 95) == 7.0


def test_summarize_variant_counts_categories_and_rows():
    cats = [rl.CAT_VIOLATION, rl.CAT_REJECTED, rl.CAT_REPLACED, rl.CAT_OTHER]
    summary = rl.summarize_variant(cats, [1.0, 2.0, 3.0, 4.0], rows_in_table=5)
    assert summary["pairs"] == 4
    assert summary["violations"] == 1
    assert summary["inserted_plus_duplicate_rejected"] == 1
    assert summary["inserted_plus_replaced"] == 1
    assert summary["other"] == 1
    assert summary["rows_in_table"] == 5
    assert summary["rows_expected_without_race"] == 4
    assert summary["resolve_ms_median"] == 2.5


def test_pair_ids_from_items_joins_query_with_reference():
    items = [
        ek.ManifestItem("R1.jpg", "ref", "R1", "refs", "R1.jpg", "refs"),
        ek.ManifestItem("R2.jpg", "ref", "R2", "refs", "R2.jpg", "refs"),
        ek.ManifestItem(
            "Q00002.jpg", "augmented", "R2", "queries", "Q00002.jpg", "queries"
        ),
        ek.ManifestItem(
            "Q00001.jpg", "augmented", "R1", "queries", "Q00001.jpg", "queries"
        ),
    ]
    got = rl.pair_ids_from_items(items)
    assert [(g[0], g[2].file_name) for g in got] == [
        ("Q00001", "R1.jpg"),
        ("Q00002", "R2.jpg"),
    ]


def test_control_sql_redirects_table_and_drops_row_lock():
    sql = 'SELECT "quality_score" FROM "image_embeddings" WHERE "id"=%s FOR UPDATE'
    out = rl.control_sql(sql)
    assert "race_control_embeddings" in out
    assert "image_embeddings" not in out
    assert "FOR UPDATE" not in out


def test_control_sql_rejects_foreign_statement():
    with pytest.raises(RuntimeError):
        rl.control_sql("SELECT 1")


def test_default_datasets_is_repo_relative_without_env():
    assert rl.default_datasets({}) == rl.ROOT / ".datasets"


def test_default_datasets_honours_env_override(tmp_path):
    got = rl.default_datasets({rl.DATASETS_ENV: str(tmp_path)})
    assert got == tmp_path
