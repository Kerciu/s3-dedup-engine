"""Tests for the pgvector insert, replace and reject decision."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional

import pytest

from const.pg import (
    NO_NEIGHBOR_DISTANCE,
    PG_DSN_DEFAULT,
    PG_DSN_ENV,
    PG_RESOLVE_LOCK_ID,
    STATUS_DUPLICATE_REJECTED,
    STATUS_INSERTED,
    STATUS_REPLACED,
)
from const.sscd import EMBEDDING_DIMENSIONS
from db import (
    DecisionOps,
    EmbeddingRepository,
    Neighbor,
    _to_vector_literal,
    decide,
    resolve_dsn,
    to_vector_literal,
)
from sql import (
    AdvisoryLockQuery,
    ClosestStoredEmbeddingQuery,
    CreateEmbeddingsTableQuery,
    CreateHnswIndexQuery,
    CreateVectorExtensionQuery,
    LockQualityScoreQuery,
    PromoteEmbeddingQuery,
    UpsertEmbeddingQuery,
)
from tests.conftest import FakeCursor, Row

InstallDb = Callable[..., FakeCursor]
THRESHOLD = 0.60
NEAR = THRESHOLD / 2
FAR = THRESHOLD * 5


def test_resolve_dsn_prefers_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(PG_DSN_ENV, "postgresql://user:pass@db:5432/other")
    assert resolve_dsn() == "postgresql://user:pass@db:5432/other"


def test_resolve_dsn_falls_back_to_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(PG_DSN_ENV, raising=False)
    assert resolve_dsn() == PG_DSN_DEFAULT


def test_repository_honours_an_explicit_dsn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(PG_DSN_ENV, "postgresql://ignored/db")
    repository = EmbeddingRepository(dsn="postgresql://explicit/db")
    assert repository.dsn == "postgresql://explicit/db"


def test_vector_literal_formats_a_bracketed_list() -> None:
    literal = _to_vector_literal([0.5] * EMBEDDING_DIMENSIONS)
    assert literal.startswith("[0.50000000,")
    assert literal.endswith("]")
    assert literal.count(",") == EMBEDDING_DIMENSIONS - 1


def test_vector_literal_rejects_the_wrong_dimension_count() -> None:
    with pytest.raises(ValueError, match=str(EMBEDDING_DIMENSIONS)):
        _to_vector_literal([0.1, 0.2])


def test_init_schema_creates_extension_table_and_hnsw_index(
    fake_db: InstallDb,
) -> None:
    cursor = fake_db()
    EmbeddingRepository(dsn="postgresql://fake/db").init_schema()
    assert cursor.executed(CreateVectorExtensionQuery().sql)
    assert cursor.executed(CreateEmbeddingsTableQuery().sql)
    assert cursor.executed(CreateHnswIndexQuery().sql)


def test_empty_table_inserts_with_the_no_neighbor_distance(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    cursor = fake_db([])
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "new.jpg", unit_embedding, 0.5, THRESHOLD
    )
    assert outcome.status == STATUS_INSERTED
    assert outcome.distance == NO_NEIGHBOR_DISTANCE
    assert outcome.existing_image_key == ""
    assert cursor.statements[0].sql == AdvisoryLockQuery().sql
    assert cursor.statements[0].positional() == (PG_RESOLVE_LOCK_ID,)
    assert cursor.executed(UpsertEmbeddingQuery().sql)


def test_distant_neighbor_inserts_and_reports_its_distance(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    rows: List[Row] = [(1, "other.jpg", 0.9, FAR)]
    cursor = fake_db(rows)
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "new.jpg", unit_embedding, 0.1, THRESHOLD
    )
    assert outcome.status == STATUS_INSERTED
    assert outcome.distance == pytest.approx(FAR)
    assert cursor.executed(UpsertEmbeddingQuery().sql)
    assert not cursor.executed(LockQualityScoreQuery().sql)


@pytest.mark.parametrize("candidate_quality", [0.3, 0.5])
def test_near_neighbor_with_equal_or_lower_quality_is_rejected(
    fake_db: InstallDb, unit_embedding: List[float], candidate_quality: float
) -> None:
    rows: List[Row] = [(7, "incumbent.jpg", 0.5, NEAR), (0.5,)]
    cursor = fake_db(rows)
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "candidate.jpg", unit_embedding, candidate_quality, THRESHOLD
    )
    assert outcome.status == STATUS_DUPLICATE_REJECTED
    assert outcome.existing_image_key == "incumbent.jpg"
    assert outcome.distance == pytest.approx(NEAR)
    assert cursor.executed(LockQualityScoreQuery().sql)
    assert not cursor.executed(UpsertEmbeddingQuery().sql)
    assert not cursor.executed(PromoteEmbeddingQuery().sql)


def test_near_neighbor_with_higher_quality_replaces_in_place(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    rows: List[Row] = [(7, "incumbent.jpg", 0.4, NEAR), (0.4,)]
    cursor = fake_db(rows)
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "better.jpg", unit_embedding, 0.95, THRESHOLD
    )
    assert outcome.status == STATUS_REPLACED
    assert outcome.existing_image_key == "incumbent.jpg"
    updates = cursor.executed(PromoteEmbeddingQuery().sql)
    assert updates
    params = updates[0].positional()
    assert params[0] == "better.jpg"
    assert params[3] == 7


def test_replace_locks_the_incumbent_before_updating(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    rows: List[Row] = [(7, "incumbent.jpg", 0.4, NEAR), (0.4,)]
    cursor = fake_db(rows)
    EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "better.jpg", unit_embedding, 0.95, THRESHOLD
    )
    executed = [statement.sql for statement in cursor.statements]
    assert executed[0] == AdvisoryLockQuery().sql
    assert executed.index(LockQualityScoreQuery().sql) < executed.index(
        PromoteEmbeddingQuery().sql
    )


def test_lock_uses_the_quality_score_read_under_the_lock(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    rows: List[Row] = [(7, "incumbent.jpg", 0.1, NEAR), (0.99,)]
    fake_db(rows)
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "candidate.jpg", unit_embedding, 0.5, THRESHOLD
    )
    assert outcome.status == STATUS_DUPLICATE_REJECTED


def test_vanished_incumbent_raises(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    rows: List[Row] = [(7, "incumbent.jpg", 0.4, NEAR)]
    fake_db(rows)
    with pytest.raises(RuntimeError, match="vanished"):
        EmbeddingRepository(dsn="postgresql://fake/db").resolve(
            "candidate.jpg", unit_embedding, 0.5, THRESHOLD
        )


def test_max_distance_is_configurable(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    rows: List[Row] = [(1, "other.jpg", 0.9, 0.4), (0.9,)]
    fake_db(rows)
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "candidate.jpg", unit_embedding, 0.1, max_distance=0.5
    )
    assert outcome.status == STATUS_DUPLICATE_REJECTED


def test_nearest_query_orders_by_cosine_distance(
    fake_db: InstallDb, unit_embedding: List[float]
) -> None:
    cursor = fake_db([])
    EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "new.jpg", unit_embedding, 0.5, THRESHOLD
    )
    assert cursor.executed(ClosestStoredEmbeddingQuery().sql)


@pytest.mark.parametrize(
    ("candidate_quality", "distance"),
    [
        (0.5, 0.0),  # retry of the same file after a failed upload
        (0.2, NEAR),  # lower-quality new version under the same name
        (0.9, NEAR),  # higher-quality new version under the same name
    ],
)
def test_neighbor_with_the_same_key_is_overwritten_not_compared(
    fake_db: InstallDb,
    unit_embedding: List[float],
    candidate_quality: float,
    distance: float,
) -> None:
    rows: List[Row] = [(7, "photo.jpg", 0.5, distance)]
    cursor = fake_db(rows)
    outcome = EmbeddingRepository(dsn="postgresql://fake/db").resolve(
        "photo.jpg", unit_embedding, candidate_quality, THRESHOLD
    )
    assert outcome.status == STATUS_INSERTED
    assert outcome.distance == pytest.approx(distance)
    assert outcome.existing_image_key == ""
    upserts = cursor.executed(UpsertEmbeddingQuery().sql)
    assert upserts and upserts[0].positional()[0] == "photo.jpg"
    assert upserts[0].positional()[2] == candidate_quality
    assert not cursor.executed(LockQualityScoreQuery().sql)
    assert not cursor.executed(PromoteEmbeddingQuery().sql)


@dataclass
class FakeOps:
    """In-memory DecisionOps recording the order of the calls made by decide."""

    neighbor: Optional[Neighbor] = None
    incumbent_quality: float = 0.0
    calls: List[str] = field(default_factory=list)
    inserted: List[tuple[str, str, float]] = field(default_factory=list)
    replaced: List[tuple[int, str, str, float]] = field(default_factory=list)

    def lock(self) -> None:
        self.calls.append("lock")

    def nearest(self, vector: str) -> Optional[Neighbor]:
        self.calls.append("nearest")
        return self.neighbor

    def lock_quality(self, row_id: int) -> float:
        self.calls.append("lock_quality")
        return self.incumbent_quality

    def insert(self, image_key: str, vector: str, quality_score: float) -> None:
        self.calls.append("insert")
        self.inserted.append((image_key, vector, quality_score))

    def replace(
        self, row_id: int, image_key: str, vector: str, quality_score: float
    ) -> None:
        self.calls.append("replace")
        self.replaced.append((row_id, image_key, vector, quality_score))


def _as_ops(ops: FakeOps) -> DecisionOps:
    return ops


def test_to_vector_literal_is_the_public_name_and_the_old_alias() -> None:
    assert to_vector_literal is _to_vector_literal


def test_decide_takes_the_lock_before_anything_else() -> None:
    ops = FakeOps()
    decide(_as_ops(ops), "new.jpg", "[0]", 0.5, THRESHOLD)
    assert ops.calls[0] == "lock"
    assert ops.calls[1] == "nearest"


def test_decide_without_a_neighbor_inserts_with_the_no_neighbor_distance() -> None:
    ops = FakeOps()
    outcome = decide(_as_ops(ops), "new.jpg", "[0]", 0.5, THRESHOLD)
    assert outcome.status == STATUS_INSERTED
    assert outcome.distance == NO_NEIGHBOR_DISTANCE == 1.0
    assert outcome.existing_image_key == ""
    assert ops.inserted == [("new.jpg", "[0]", 0.5)]
    assert ops.calls == ["lock", "nearest", "insert"]


def test_decide_with_a_distant_neighbor_inserts_and_keeps_its_distance() -> None:
    ops = FakeOps(neighbor=Neighbor(1, "other.jpg", 0.9, FAR))
    outcome = decide(_as_ops(ops), "new.jpg", "[0]", 0.1, THRESHOLD)
    assert outcome.status == STATUS_INSERTED
    assert outcome.distance == pytest.approx(FAR)
    assert ops.inserted == [("new.jpg", "[0]", 0.1)]
    assert "lock_quality" not in ops.calls


def test_decide_with_the_own_key_overwrites_without_comparing() -> None:
    ops = FakeOps(neighbor=Neighbor(7, "photo.jpg", 0.5, NEAR))
    outcome = decide(_as_ops(ops), "photo.jpg", "[0]", 0.2, THRESHOLD)
    assert outcome.status == STATUS_INSERTED
    assert outcome.distance == pytest.approx(NEAR)
    assert outcome.existing_image_key == ""
    assert ops.inserted == [("photo.jpg", "[0]", 0.2)]
    assert "lock_quality" not in ops.calls
    assert not ops.replaced


@pytest.mark.parametrize("candidate_quality", [0.3, 0.5])
def test_decide_rejects_equal_or_lower_quality(candidate_quality: float) -> None:
    ops = FakeOps(
        neighbor=Neighbor(7, "incumbent.jpg", 0.5, NEAR), incumbent_quality=0.5
    )
    outcome = decide(_as_ops(ops), "candidate.jpg", "[0]", candidate_quality, THRESHOLD)
    assert outcome.status == STATUS_DUPLICATE_REJECTED
    assert outcome.existing_image_key == "incumbent.jpg"
    assert outcome.distance == pytest.approx(NEAR)
    assert ops.calls == ["lock", "nearest", "lock_quality"]


def test_decide_replaces_when_the_candidate_has_higher_quality() -> None:
    ops = FakeOps(
        neighbor=Neighbor(7, "incumbent.jpg", 0.4, NEAR), incumbent_quality=0.4
    )
    outcome = decide(_as_ops(ops), "better.jpg", "[0]", 0.95, THRESHOLD)
    assert outcome.status == STATUS_REPLACED
    assert outcome.existing_image_key == "incumbent.jpg"
    assert ops.replaced == [(7, "better.jpg", "[0]", 0.95)]
    assert ops.calls == ["lock", "nearest", "lock_quality", "replace"]


def test_decide_uses_the_quality_re_read_under_the_lock() -> None:
    ops = FakeOps(
        neighbor=Neighbor(7, "incumbent.jpg", 0.1, NEAR), incumbent_quality=0.99
    )
    outcome = decide(_as_ops(ops), "candidate.jpg", "[0]", 0.5, THRESHOLD)
    assert outcome.status == STATUS_DUPLICATE_REJECTED
