"""Tests for the RDS Data API repository, driven through botocore's Stubber."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from const.lambda_fn import DATA_API_RESUMING_ERROR
from const.pg import (
    NO_NEIGHBOR_DISTANCE,
    PG_RESOLVE_LOCK_ID,
    STATUS_DUPLICATE_REJECTED,
    STATUS_INSERTED,
    STATUS_REPLACED,
)
from data_api import (
    DataApiRepository,
    ResumeRetry,
    to_data_api_sql,
    to_sql_parameters,
)
from db import DedupOutcome, to_vector_literal
from sql import (
    AdvisoryLockQuery,
    ClosestStoredEmbeddingQuery,
    CreateEmbeddingsTableQuery,
    CreateHnswIndexQuery,
    CreateVectorExtensionQuery,
    LockQualityScoreQuery,
    PromoteEmbeddingQuery,
    SQLQuery,
    UpsertEmbeddingQuery,
)
from sql_decisions import (
    CreateDecisionsTableQuery,
    InsertDecisionQuery,
    SelectDecisionQuery,
)

CLUSTER_ARN = "arn:aws:rds:eu-central-1:123456789012:cluster:dedup"
SECRET_ARN = "arn:aws:secretsmanager:eu-central-1:123456789012:secret:dedup-AbCdEf"
DATABASE = "dedup"
TRANSACTION_ID = "tx-0001"
EVENT_KEY = "raw-tickets-bucket/incoming/new.jpg/0055AED6DCD90281E5"
THRESHOLD = 0.60

Field = Dict[str, object]
Params = List[Dict[str, object]]


@dataclass
class FakeClock:
    """Monotonic clock that only moves when the fake sleep is called."""

    now: float = 0.0
    sleeps: List[float] = field(default_factory=list)

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@dataclass
class DataApiScript:
    """Queues the expected Data API calls, in order, on a Stubber."""

    stubber: Stubber

    def target(self) -> Dict[str, object]:
        return {
            "resourceArn": CLUSTER_ARN,
            "secretArn": SECRET_ARN,
            "database": DATABASE,
        }

    def begin(self, transaction_id: str = TRANSACTION_ID) -> None:
        self.stubber.add_response(
            "begin_transaction", {"transactionId": transaction_id}, self.target()
        )

    def begin_error(self, code: str) -> None:
        self.stubber.add_client_error(
            "begin_transaction",
            service_error_code=code,
            service_message="paused",
            http_status_code=400,
            expected_params=self.target(),
        )

    def execute(
        self,
        query: SQLQuery,
        parameters: Optional[Params] = None,
        records: Optional[List[List[Field]]] = None,
    ) -> None:
        expected: Dict[str, object] = {
            **self.target(),
            "sql": to_data_api_sql(query.sql)[0],
            "transactionId": TRANSACTION_ID,
        }
        if parameters:
            expected["parameters"] = parameters
        response: Dict[str, object] = {"numberOfRecordsUpdated": 0}
        if records is not None:
            response["records"] = records
        self.stubber.add_response("execute_statement", response, expected)

    def execute_error(self, query: SQLQuery, parameters: Params, code: str) -> None:
        self.stubber.add_client_error(
            "execute_statement",
            service_error_code=code,
            service_message="boom",
            http_status_code=400,
            expected_params={
                **self.target(),
                "sql": to_data_api_sql(query.sql)[0],
                "transactionId": TRANSACTION_ID,
                "parameters": parameters,
            },
        )

    def finish(self, operation: str) -> None:
        self.stubber.add_response(
            operation,
            {"transactionStatus": "Transaction Committed"},
            {
                "resourceArn": CLUSTER_ARN,
                "secretArn": SECRET_ARN,
                "transactionId": TRANSACTION_ID,
            },
        )

    def lock(self) -> None:
        self.execute(AdvisoryLockQuery(), [_long("p1", PG_RESOLVE_LOCK_ID)])

    def stored_decision(self, row: Optional[List[Field]] = None) -> None:
        self.execute(
            SelectDecisionQuery(),
            [_string("p1", EVENT_KEY)],
            records=[row] if row is not None else [],
        )

    def nearest(self, vector: str, row: Optional[List[Field]] = None) -> None:
        self.execute(
            ClosestStoredEmbeddingQuery(),
            [_string("vector", vector)],
            records=[row] if row is not None else [],
        )

    def record(self, outcome: DedupOutcome) -> None:
        self.execute(
            InsertDecisionQuery(),
            [
                _string("p1", EVENT_KEY),
                _string("p2", outcome.status),
                _double("p3", outcome.distance),
                _string("p4", outcome.existing_image_key),
            ],
        )


def _string(name: str, value: str) -> Dict[str, object]:
    return {"name": name, "value": {"stringValue": value}}


def _double(name: str, value: float) -> Dict[str, object]:
    return {"name": name, "value": {"doubleValue": value}}


def _long(name: str, value: int) -> Dict[str, object]:
    return {"name": name, "value": {"longValue": value}}


def _neighbor_row(
    row_id: int, key: str, quality: float, distance: float
) -> List[Field]:
    return [
        {"longValue": row_id},
        {"stringValue": key},
        {"doubleValue": quality},
        {"doubleValue": distance},
    ]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def stubbed(
    clock: FakeClock,
) -> Iterator[Tuple[DataApiRepository, DataApiScript]]:
    client = boto3.client(
        "rds-data",
        region_name="eu-central-1",
        aws_access_key_id="testing",
        aws_secret_access_key="testing",
    )
    repository = DataApiRepository(
        resource_arn=CLUSTER_ARN,
        secret_arn=SECRET_ARN,
        database=DATABASE,
        client=client,
        retry=ResumeRetry(sleep=clock.sleep, clock=clock.time),
    )
    with Stubber(client) as stubber:
        yield repository, DataApiScript(stubber)
        stubber.assert_no_pending_responses()


@pytest.fixture
def vector(unit_embedding: List[float]) -> str:
    return to_vector_literal(unit_embedding)


def test_new_image_is_inserted_and_logged_in_one_transaction(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    unit_embedding: List[float],
    vector: str,
) -> None:
    repository, script = stubbed
    expected = DedupOutcome(STATUS_INSERTED, NO_NEIGHBOR_DISTANCE, "")
    script.begin()
    script.lock()
    script.stored_decision()
    script.nearest(vector)
    script.execute(
        UpsertEmbeddingQuery(),
        [_string("p1", "new.jpg"), _string("p2", vector), _double("p3", 0.5)],
    )
    script.record(expected)
    script.finish("commit_transaction")

    outcome = repository.resolve_once(
        EVENT_KEY, "new.jpg", unit_embedding, 0.5, THRESHOLD
    )

    assert outcome == expected


def test_better_candidate_replaces_the_incumbent_row(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    unit_embedding: List[float],
    vector: str,
) -> None:
    repository, script = stubbed
    expected = DedupOutcome(STATUS_REPLACED, 0.1, "old.jpg")
    script.begin()
    script.lock()
    script.stored_decision()
    script.nearest(vector, _neighbor_row(7, "old.jpg", 0.3, 0.1))
    script.execute(
        LockQualityScoreQuery(), [_long("p1", 7)], records=[[{"doubleValue": 0.3}]]
    )
    script.execute(
        PromoteEmbeddingQuery(),
        [
            _string("p1", "new.jpg"),
            _string("p2", vector),
            _double("p3", 0.9),
            _long("p4", 7),
        ],
    )
    script.record(expected)
    script.finish("commit_transaction")

    outcome = repository.resolve_once(
        EVENT_KEY, "new.jpg", unit_embedding, 0.9, THRESHOLD
    )

    assert outcome == expected


def test_worse_candidate_is_rejected_and_the_rejection_is_logged(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    unit_embedding: List[float],
    vector: str,
) -> None:
    repository, script = stubbed
    expected = DedupOutcome(STATUS_DUPLICATE_REJECTED, 0.1, "old.jpg")
    script.begin()
    script.lock()
    script.stored_decision()
    script.nearest(vector, _neighbor_row(7, "old.jpg", 0.8, 0.1))
    script.execute(
        LockQualityScoreQuery(), [_long("p1", 7)], records=[[{"doubleValue": 0.8}]]
    )
    script.record(expected)
    script.finish("commit_transaction")

    outcome = repository.resolve_once(
        EVENT_KEY, "new.jpg", unit_embedding, 0.2, THRESHOLD
    )

    assert outcome == expected


def test_stored_decision_is_replayed_without_deciding_again(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    unit_embedding: List[float],
) -> None:
    repository, script = stubbed
    script.begin()
    script.lock()
    script.stored_decision(
        [
            {"stringValue": STATUS_REPLACED},
            {"doubleValue": 0.12},
            {"stringValue": "old.jpg"},
        ]
    )
    script.finish("commit_transaction")

    outcome = repository.resolve_once(
        EVENT_KEY, "new.jpg", unit_embedding, 0.9, THRESHOLD
    )

    assert outcome == DedupOutcome(STATUS_REPLACED, 0.12, "old.jpg")


def test_statement_error_rolls_the_transaction_back(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    unit_embedding: List[float],
    vector: str,
) -> None:
    repository, script = stubbed
    script.begin()
    script.lock()
    script.stored_decision()
    script.execute_error(
        ClosestStoredEmbeddingQuery(),
        [_string("vector", vector)],
        "DatabaseErrorException",
    )
    script.finish("rollback_transaction")

    with pytest.raises(ClientError) as raised:
        repository.resolve_once(EVENT_KEY, "new.jpg", unit_embedding, 0.5, THRESHOLD)

    assert raised.value.response["Error"]["Code"] == "DatabaseErrorException"


def test_python_error_inside_the_transaction_rolls_it_back(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    unit_embedding: List[float],
    vector: str,
) -> None:
    repository, script = stubbed
    script.begin()
    script.lock()
    script.stored_decision()
    script.nearest(vector, _neighbor_row(7, "old.jpg", 0.3, 0.1))
    script.execute(LockQualityScoreQuery(), [_long("p1", 7)], records=[])
    script.finish("rollback_transaction")

    with pytest.raises(RuntimeError, match="vanished"):
        repository.resolve_once(EVENT_KEY, "new.jpg", unit_embedding, 0.9, THRESHOLD)


def test_init_schema_creates_every_object_under_the_lock(
    stubbed: Tuple[DataApiRepository, DataApiScript],
) -> None:
    repository, script = stubbed
    script.begin()
    script.lock()
    for query in (
        CreateVectorExtensionQuery(),
        CreateEmbeddingsTableQuery(),
        CreateHnswIndexQuery(),
        CreateDecisionsTableQuery(),
    ):
        script.execute(query)
    script.finish("commit_transaction")

    repository.init_schema()


def test_resuming_cluster_is_retried_with_exponential_backoff(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    clock: FakeClock,
    unit_embedding: List[float],
) -> None:
    repository, script = stubbed
    script.begin_error(DATA_API_RESUMING_ERROR)
    script.begin_error(DATA_API_RESUMING_ERROR)
    script.begin_error(DATA_API_RESUMING_ERROR)
    script.begin()
    script.lock()
    script.stored_decision(
        [{"stringValue": STATUS_INSERTED}, {"doubleValue": 1.0}, {"stringValue": ""}]
    )
    script.finish("commit_transaction")

    repository.resolve_once(EVENT_KEY, "new.jpg", unit_embedding, 0.5, THRESHOLD)

    assert clock.sleeps == [1.0, 2.0, 4.0]


def test_resume_retry_gives_up_after_the_45_second_budget(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    clock: FakeClock,
    unit_embedding: List[float],
) -> None:
    repository, script = stubbed
    for _ in range(7):
        script.begin_error(DATA_API_RESUMING_ERROR)

    with pytest.raises(ClientError) as raised:
        repository.resolve_once(EVENT_KEY, "new.jpg", unit_embedding, 0.5, THRESHOLD)

    assert raised.value.response["Error"]["Code"] == DATA_API_RESUMING_ERROR
    assert clock.sleeps == [1.0, 2.0, 4.0, 8.0, 16.0, 14.0]
    assert sum(clock.sleeps) == ResumeRetry.BUDGET


def test_other_errors_are_not_retried(
    stubbed: Tuple[DataApiRepository, DataApiScript],
    clock: FakeClock,
    unit_embedding: List[float],
) -> None:
    repository, script = stubbed
    script.begin_error("BadRequestException")

    with pytest.raises(ClientError):
        repository.resolve_once(EVENT_KEY, "new.jpg", unit_embedding, 0.5, THRESHOLD)

    assert clock.sleeps == []


@pytest.mark.parametrize(
    ("query", "expected_sql", "expected_names"),
    [
        (AdvisoryLockQuery(), "SELECT pg_advisory_xact_lock(:p1)", ["p1"]),
        (
            ClosestStoredEmbeddingQuery(),
            'SELECT "id","image_key","quality_score","embedding" <=> :vector::vector'
            ' FROM "image_embeddings" ORDER BY "embedding" <=> :vector::vector'
            " LIMIT 1",
            ["vector"],
        ),
        (
            LockQualityScoreQuery(),
            'SELECT "quality_score" FROM "image_embeddings" WHERE "id"=:p1 FOR UPDATE',
            ["p1"],
        ),
        (
            UpsertEmbeddingQuery(),
            'INSERT INTO "image_embeddings" ("image_key","embedding","quality_score")'
            ' VALUES (:p1,:p2::vector,:p3) ON CONFLICT ("image_key") DO UPDATE SET'
            ' "embedding"=EXCLUDED."embedding","quality_score"=EXCLUDED."quality_score"',
            ["p1", "p2", "p3"],
        ),
        (
            PromoteEmbeddingQuery(),
            'UPDATE "image_embeddings" SET "image_key"=:p1,"embedding"=:p2::vector,'
            '"quality_score"=:p3 WHERE "id"=:p4',
            ["p1", "p2", "p3", "p4"],
        ),
        (
            SelectDecisionQuery(),
            'SELECT "status","distance","existing_image_key" FROM "dedup_decisions"'
            ' WHERE "idempotency_key"=:p1',
            ["p1"],
        ),
        (
            InsertDecisionQuery(),
            'INSERT INTO "dedup_decisions" ("idempotency_key","status","distance",'
            '"existing_image_key") VALUES (:p1,:p2,:p3,:p4)',
            ["p1", "p2", "p3", "p4"],
        ),
    ],
)
def test_runtime_statements_translate_to_named_parameters(
    query: SQLQuery, expected_sql: str, expected_names: List[str]
) -> None:
    sql, names = to_data_api_sql(query.sql)

    assert sql == expected_sql
    assert names == expected_names
    assert sql.count("::vector") == query.sql.count("::vector")


@pytest.mark.parametrize(
    "query",
    [
        CreateVectorExtensionQuery(),
        CreateEmbeddingsTableQuery(),
        CreateHnswIndexQuery(),
        CreateDecisionsTableQuery(),
    ],
)
def test_schema_statements_pass_through_unchanged(query: SQLQuery) -> None:
    assert to_data_api_sql(query.sql) == (query.sql, [])


def test_translation_leaves_casts_and_escaped_percent_alone() -> None:
    sql, names = to_data_api_sql("SELECT %s::text, '100%%', %(a)s::vector, %(a)s")

    assert sql == "SELECT :p1::text, '100%', :a::vector, :a"
    assert names == ["p1", "a"]


def test_parameters_are_typed_by_python_type() -> None:
    values: Mapping[str, str | int | float] = {
        "vector": "[0.1,0.2]",
        "quality": 0.75,
        "id": 42,
    }

    parameters = to_sql_parameters(["vector", "quality", "id"], values)

    assert parameters == [
        _string("vector", "[0.1,0.2]"),
        _double("quality", 0.75),
        _long("id", 42),
    ]


@pytest.mark.parametrize(
    ("names", "values"),
    [
        (["p1"], {"p1": True}),
        (["p1", "p2"], {"p1": "x"}),
    ],
)
def test_parameters_reject_booleans_and_unbound_placeholders(
    names: Sequence[str], values: Mapping[str, str | int | float]
) -> None:
    with pytest.raises((TypeError, ValueError)):
        to_sql_parameters(names, values)
