"""pgvector-backed repository resolving image deduplication decisions atomically."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Optional, Protocol, Sequence

import psycopg
from psycopg import Cursor
from psycopg.rows import TupleRow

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
from logger import get_logger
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

log = get_logger()


def resolve_dsn() -> str:
    """Returns the configured PostgreSQL DSN or the local development default."""
    dsn = os.getenv(PG_DSN_ENV)
    return dsn if dsn else PG_DSN_DEFAULT


@dataclass(frozen=True)
class DedupOutcome:
    """Decision taken for an embedding against its nearest stored neighbor."""

    status: str
    distance: float
    existing_image_key: str


@dataclass(frozen=True)
class Neighbor:
    """Nearest stored embedding row and its cosine distance to the candidate."""

    row_id: int
    image_key: str
    quality_score: float
    distance: float


@dataclass(frozen=True)
class EmbeddingRepository:
    """Owns the embeddings schema and the insert, replace or reject decision."""

    dsn: str = field(default_factory=resolve_dsn)

    def init_schema(self) -> None:
        """Creates the vector extension, embeddings table and HNSW index if absent."""
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(CreateVectorExtensionQuery().sql)
            cur.execute(CreateEmbeddingsTableQuery().sql)
            cur.execute(CreateHnswIndexQuery().sql)

    def resolve(
        self,
        image_key: str,
        embedding: Sequence[float],
        quality_score: float,
        max_distance: float,
    ) -> DedupOutcome:
        """Inserts, replaces or rejects the candidate inside a single transaction."""
        vector = to_vector_literal(embedding)
        with psycopg.connect(self.dsn) as conn:
            with conn.transaction(), conn.cursor() as cur:
                return decide(
                    _PsycopgOps(cur), image_key, vector, quality_score, max_distance
                )


class DecisionOps(Protocol):
    """Statements the decision needs, executed by whichever database client."""

    def lock(self) -> None:
        """Takes the global advisory lock for the rest of the transaction."""
        ...

    def nearest(self, vector: str) -> Optional[Neighbor]:
        """Returns the closest stored embedding by cosine distance, if any."""
        ...

    def lock_quality(self, row_id: int) -> float:
        """Locks the incumbent row and re-reads its authoritative quality."""
        ...

    def insert(self, image_key: str, vector: str, quality_score: float) -> None:
        """Stores a new embedding, overwriting any row with the same key."""
        ...

    def replace(
        self, row_id: int, image_key: str, vector: str, quality_score: float
    ) -> None:
        """Promotes the candidate in place of the incumbent row."""
        ...


def decide(
    ops: DecisionOps,
    image_key: str,
    vector: str,
    quality_score: float,
    max_distance: float,
) -> DedupOutcome:
    """Takes the insert, overwrite, reject or replace decision through ``ops``."""
    ops.lock()
    neighbor = ops.nearest(vector)
    log.debug(
        "nearest neighbor for %s: %s",
        image_key,
        neighbor or "none",
    )
    if neighbor is None or neighbor.distance > max_distance:
        ops.insert(image_key, vector, quality_score)
        distance = NO_NEIGHBOR_DISTANCE if neighbor is None else neighbor.distance
        return DedupOutcome(STATUS_INSERTED, distance, "")

    if neighbor.image_key == image_key:
        # The nearest row is this key's own earlier vector: a retry
        # after a failed S3/DynamoDB write, or a new version under
        # the same name. Comparing the file with itself would reject
        # it for good, so the key's row is overwritten instead.
        ops.insert(image_key, vector, quality_score)
        return DedupOutcome(STATUS_INSERTED, neighbor.distance, "")

    incumbent_quality = ops.lock_quality(neighbor.row_id)
    if quality_score <= incumbent_quality:
        return DedupOutcome(
            STATUS_DUPLICATE_REJECTED,
            neighbor.distance,
            neighbor.image_key,
        )

    ops.replace(neighbor.row_id, image_key, vector, quality_score)
    return DedupOutcome(
        STATUS_REPLACED,
        neighbor.distance,
        neighbor.image_key,
    )


@dataclass(frozen=True)
class _PsycopgOps:
    """DecisionOps executing each statement on one open psycopg cursor."""

    cur: Cursor[TupleRow]

    def lock(self) -> None:
        self.cur.execute(AdvisoryLockQuery().sql, (PG_RESOLVE_LOCK_ID,))

    def nearest(self, vector: str) -> Optional[Neighbor]:
        self.cur.execute(ClosestStoredEmbeddingQuery().sql, {"vector": vector})
        row = self.cur.fetchone()
        if row is None:
            return None
        return Neighbor(
            row_id=int(row[0]),
            image_key=str(row[1]),
            quality_score=float(row[2]),
            distance=float(row[3]),
        )

    def lock_quality(self, row_id: int) -> float:
        self.cur.execute(LockQualityScoreQuery().sql, (row_id,))
        row = self.cur.fetchone()
        if row is None:
            raise RuntimeError(f"embedding row {row_id} vanished mid-transaction")
        return float(row[0])

    def insert(self, image_key: str, vector: str, quality_score: float) -> None:
        self.cur.execute(
            UpsertEmbeddingQuery().sql,
            (image_key, vector, quality_score),
        )

    def replace(
        self, row_id: int, image_key: str, vector: str, quality_score: float
    ) -> None:
        self.cur.execute(
            PromoteEmbeddingQuery().sql,
            (image_key, vector, quality_score, row_id),
        )


def to_vector_literal(embedding: Sequence[float]) -> str:
    """Formats an embedding as a pgvector bracketed literal."""
    if len(embedding) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"expected {EMBEDDING_DIMENSIONS} dimensions, got {len(embedding)}"
        )
    return "[" + ",".join(f"{value:.8f}" for value in embedding) + "]"


_to_vector_literal = to_vector_literal
