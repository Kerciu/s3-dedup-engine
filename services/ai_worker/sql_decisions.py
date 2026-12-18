"""Idempotent decision log statements rendered with PyPika."""

from __future__ import annotations

from dataclasses import dataclass

from pypika import Column, Parameter, PostgreSQLQuery, Query, Table
from pypika.terms import Function

from const.lambda_fn import PG_DECISIONS_TABLE
from sql import SQLQuery

DECISIONS = Table(PG_DECISIONS_TABLE)


@dataclass(frozen=True)
class CreateDecisionsTableQuery(SQLQuery):
    """Decision log keyed by the S3 event idempotency key."""

    def build(self) -> str:
        return str(
            Query.create_table(DECISIONS)
            .if_not_exists()
            .columns(
                Column("idempotency_key", "TEXT", nullable=False),
                Column("status", "TEXT", nullable=False),
                Column("distance", "DOUBLE PRECISION", nullable=False),
                Column("existing_image_key", "TEXT", nullable=False),
                Column(
                    "decided_at",
                    "TIMESTAMPTZ",
                    nullable=False,
                    default=Function("NOW"),
                ),
            )
            .primary_key("idempotency_key")
        )


@dataclass(frozen=True)
class SelectDecisionQuery(SQLQuery):
    """Stored outcome of an already decided event, in DedupOutcome field order."""

    def build(self) -> str:
        return str(
            PostgreSQLQuery.from_(DECISIONS)
            .select(DECISIONS.status, DECISIONS.distance, DECISIONS.existing_image_key)
            .where(DECISIONS.idempotency_key == Parameter("%s"))
        )


@dataclass(frozen=True)
class InsertDecisionQuery(SQLQuery):
    """Records the outcome in the same transaction as the embedding change."""

    def build(self) -> str:
        return str(
            PostgreSQLQuery.into(DECISIONS)
            .columns(
                DECISIONS.idempotency_key,
                DECISIONS.status,
                DECISIONS.distance,
                DECISIONS.existing_image_key,
            )
            .insert(Parameter("%s"), Parameter("%s"), Parameter("%s"), Parameter("%s"))
        )
