"""RDS Data API repository running the dedup decision against Aurora pgvector."""

from __future__ import annotations

import re
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import (
    Callable,
    ClassVar,
    Dict,
    Iterator,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Tuple,
    TypeVar,
    Union,
)

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from const.lambda_fn import (
    DATA_API_CONNECT_TIMEOUT_SECONDS,
    DATA_API_READ_TIMEOUT_SECONDS,
    DATA_API_RESUMING_ERROR,
    DATA_API_RETRY_BACKOFF,
    DATA_API_RETRY_BUDGET_SECONDS,
    DATA_API_RETRY_INITIAL_DELAY_SECONDS,
    DATA_API_SERVICE,
)
from const.pg import PG_RESOLVE_LOCK_ID
from db import DedupOutcome, Neighbor, decide, to_vector_literal
from logger import get_logger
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

log = get_logger()

T = TypeVar("T")
ParamValue = Union[str, int, float]
Field = Mapping[str, object]
Record = Sequence[Field]
Response = Mapping[str, object]

_PLACEHOLDER = re.compile(r"%%|%\((\w+)\)s|%s")


class RdsDataClient(Protocol):
    """The four rds-data operations the repository calls, as boto3 exposes them."""

    def begin_transaction(self, **kwargs: object) -> Response: ...

    def execute_statement(self, **kwargs: object) -> Response: ...

    def commit_transaction(self, **kwargs: object) -> Response: ...

    def rollback_transaction(self, **kwargs: object) -> Response: ...


def data_api_client(region_name: Optional[str] = None) -> RdsDataClient:
    """Builds an rds-data client with the read timeout AWS recommends."""
    config = Config(
        read_timeout=DATA_API_READ_TIMEOUT_SECONDS,
        connect_timeout=DATA_API_CONNECT_TIMEOUT_SECONDS,
        retries={"mode": "standard"},
    )
    client: RdsDataClient = boto3.client(
        DATA_API_SERVICE, region_name=region_name, config=config
    )
    return client


def to_data_api_sql(sql: str) -> Tuple[str, List[str]]:
    """Rewrites psycopg placeholders into Data API named parameters.

    ``%(name)s`` becomes ``:name`` and each bare ``%s`` becomes ``:p1``,
    ``:p2``, ... in order of appearance. Only ``%`` sequences are touched, so
    ``::vector`` casts and the rest of the statement stay byte-identical.
    Returns the statement and the parameter names in first-use order.
    """
    names: List[str] = []
    positional = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal positional
        if match.group(0) == "%%":
            return "%"
        name = match.group(1)
        if name is None:
            positional += 1
            name = f"p{positional}"
        if name not in names:
            names.append(name)
        return f":{name}"

    return _PLACEHOLDER.sub(replace, sql), names


def to_sql_parameters(
    names: Sequence[str], values: Mapping[str, ParamValue]
) -> List[Dict[str, object]]:
    """Types each bound value as a Data API ``SqlParameter``.

    ``str`` maps to ``stringValue`` (the vector literal included, cast in SQL
    by ``::vector``), ``float`` to ``doubleValue`` and ``int`` to ``longValue``.
    """
    if set(names) != set(values):
        raise ValueError(
            f"parameters {sorted(values)} do not match placeholders {list(names)}"
        )
    return [{"name": name, "value": _typed_value(values[name])} for name in names]


def _typed_value(value: ParamValue) -> Dict[str, object]:
    """Wraps one Python value in the Data API field union."""
    if isinstance(value, bool):
        raise TypeError("boolean parameters are not used by the dedup statements")
    if isinstance(value, str):
        return {"stringValue": value}
    if isinstance(value, int):
        return {"longValue": value}
    return {"doubleValue": float(value)}


@dataclass(frozen=True)
class ResumeRetry:
    """Retries a Data API call while a paused Aurora cluster resumes."""

    RETRYABLE_CODES: ClassVar[frozenset[str]] = frozenset({DATA_API_RESUMING_ERROR})
    INITIAL_DELAY: ClassVar[float] = DATA_API_RETRY_INITIAL_DELAY_SECONDS
    BACKOFF: ClassVar[float] = DATA_API_RETRY_BACKOFF
    BUDGET: ClassVar[float] = DATA_API_RETRY_BUDGET_SECONDS

    sleep: Callable[[float], None] = field(default=time.sleep)
    clock: Callable[[], float] = field(default=time.monotonic)

    def call(self, request: Callable[[], T]) -> T:
        """Runs ``request``, backing off exponentially until the budget is spent."""
        started = self.clock()
        delay = self.INITIAL_DELAY
        while True:
            try:
                return request()
            except ClientError as error:
                code = str(error.response.get("Error", {}).get("Code", ""))
                remaining = self.BUDGET - (self.clock() - started)
                if code not in self.RETRYABLE_CODES or remaining <= 0:
                    raise
                wait = min(delay, remaining)
                log.warning("%s, retrying in %.1f s", code, wait)
                self.sleep(wait)
                delay *= self.BACKOFF


@dataclass(frozen=True)
class _DataApiTransaction:
    """Executes statements inside one open Data API transaction."""

    repository: DataApiRepository
    transaction_id: str

    def execute(
        self,
        query: SQLQuery,
        values: Union[Sequence[ParamValue], Mapping[str, ParamValue]] = (),
    ) -> List[Record]:
        """Runs ``query`` with its psycopg placeholders bound by name."""
        sql, names = to_data_api_sql(query.sql)
        if not isinstance(values, Mapping):
            if len(values) != len(names):
                raise ValueError(
                    f"{len(values)} values for {len(names)} placeholders in {sql}"
                )
            values = dict(zip(names, values))
        request: Dict[str, object] = {
            **self.repository.target(),
            "sql": sql,
            "transactionId": self.transaction_id,
        }
        if names:
            request["parameters"] = to_sql_parameters(names, values)
        client = self.repository.client
        response = self.repository.retry.call(
            lambda: client.execute_statement(**request)
        )
        return _records(response)


@dataclass
class _DataApiOps:
    """DecisionOps over the Data API, plus the decision log statements."""

    tx: _DataApiTransaction
    LOCK_ID: ClassVar[int] = PG_RESOLVE_LOCK_ID
    locked: bool = field(default=False, init=False)

    def lock(self) -> None:
        # resolve_once takes the lock before reading the decision log, and
        # decide() asks again; one call per transaction is enough.
        if self.locked:
            return
        self.tx.execute(AdvisoryLockQuery(), (self.LOCK_ID,))
        self.locked = True

    def nearest(self, vector: str) -> Optional[Neighbor]:
        rows = self.tx.execute(ClosestStoredEmbeddingQuery(), {"vector": vector})
        if not rows:
            return None
        row = rows[0]
        return Neighbor(
            row_id=_long(row[0]),
            image_key=_string(row[1]),
            quality_score=_double(row[2]),
            distance=_double(row[3]),
        )

    def lock_quality(self, row_id: int) -> float:
        rows = self.tx.execute(LockQualityScoreQuery(), (int(row_id),))
        if not rows:
            raise RuntimeError(f"embedding row {row_id} vanished mid-transaction")
        return _double(rows[0][0])

    def insert(self, image_key: str, vector: str, quality_score: float) -> None:
        self.tx.execute(
            UpsertEmbeddingQuery(), (image_key, vector, float(quality_score))
        )

    def replace(
        self, row_id: int, image_key: str, vector: str, quality_score: float
    ) -> None:
        self.tx.execute(
            PromoteEmbeddingQuery(),
            (image_key, vector, float(quality_score), int(row_id)),
        )

    def stored_decision(self, idempotency_key: str) -> Optional[DedupOutcome]:
        """Returns the outcome already committed for this event, if any."""
        rows = self.tx.execute(SelectDecisionQuery(), (idempotency_key,))
        if not rows:
            return None
        row = rows[0]
        return DedupOutcome(
            status=_string(row[0]),
            distance=_double(row[1]),
            existing_image_key=_string(row[2]),
        )

    def record_decision(self, idempotency_key: str, outcome: DedupOutcome) -> None:
        """Writes the outcome next to the embedding change it caused."""
        self.tx.execute(
            InsertDecisionQuery(),
            (
                idempotency_key,
                outcome.status,
                float(outcome.distance),
                outcome.existing_image_key,
            ),
        )


@dataclass(frozen=True)
class DataApiRepository:
    """Aurora PostgreSQL repository reached through the RDS Data API.

    Each decision is one Data API transaction holding
    ``pg_advisory_xact_lock``. The Data API runs ``DISCARD ALL`` between calls
    on pooled connections, so only transaction-scoped state is used.
    """

    LOCK_ID: ClassVar[int] = PG_RESOLVE_LOCK_ID
    SCHEMA: ClassVar[Tuple[SQLQuery, ...]] = (
        CreateVectorExtensionQuery(),
        CreateEmbeddingsTableQuery(),
        CreateHnswIndexQuery(),
        CreateDecisionsTableQuery(),
    )

    resource_arn: str
    secret_arn: str
    database: str
    client: RdsDataClient
    retry: ResumeRetry = field(default_factory=ResumeRetry)

    def target(self) -> Dict[str, object]:
        """Returns the cluster, secret and database every call names."""
        return {
            "resourceArn": self.resource_arn,
            "secretArn": self.secret_arn,
            "database": self.database,
        }

    def init_schema(self) -> None:
        """Creates the extension, tables and index under the advisory lock.

        The lock keeps concurrent cold starts from racing on
        ``CREATE ... IF NOT EXISTS``.
        """
        with self._transaction() as tx:
            tx.execute(AdvisoryLockQuery(), (self.LOCK_ID,))
            for query in self.SCHEMA:
                tx.execute(query)

    def resolve_once(
        self,
        idempotency_key: str,
        image_key: str,
        embedding: Sequence[float],
        quality_score: float,
        max_distance: float,
    ) -> DedupOutcome:
        """Decides the event at most once, replaying a committed decision.

        The decision log is read after the advisory lock and written in the
        same transaction as the embedding change, so a redelivered event
        returns the stored outcome instead of being decided again.
        """
        vector = to_vector_literal(embedding)
        with self._transaction() as tx:
            ops = _DataApiOps(tx)
            ops.lock()
            stored = ops.stored_decision(idempotency_key)
            if stored is not None:
                log.debug("replaying stored decision for %s", idempotency_key)
                return stored
            outcome = decide(ops, image_key, vector, quality_score, max_distance)
            ops.record_decision(idempotency_key, outcome)
            return outcome

    @contextmanager
    def _transaction(self) -> Iterator[_DataApiTransaction]:
        """Begins a transaction, commits on success and rolls back on any error."""
        target = self.target()
        begun = self.retry.call(lambda: self.client.begin_transaction(**target))
        transaction_id = begun.get("transactionId")
        if not isinstance(transaction_id, str):
            raise RuntimeError("BeginTransaction returned no transactionId")
        try:
            yield _DataApiTransaction(self, transaction_id)
            self.retry.call(
                lambda: self.client.commit_transaction(
                    resourceArn=self.resource_arn,
                    secretArn=self.secret_arn,
                    transactionId=transaction_id,
                )
            )
        except BaseException:
            self._rollback(transaction_id)
            raise

    def _rollback(self, transaction_id: str) -> None:
        """Rolls back without masking the error that caused it."""
        try:
            self.retry.call(
                lambda: self.client.rollback_transaction(
                    resourceArn=self.resource_arn,
                    secretArn=self.secret_arn,
                    transactionId=transaction_id,
                )
            )
        except (ClientError, BotoCoreError) as error:
            # The Data API rolls an idle transaction back after 3 minutes.
            log.warning("rollback of %s failed: %s", transaction_id, error)


def _records(response: Response) -> List[Record]:
    """Returns the result rows as lists of Data API field unions."""
    records = response.get("records", [])
    if not isinstance(records, list):
        raise TypeError("ExecuteStatement records is not a list")
    rows: List[Record] = []
    for record in records:
        if not isinstance(record, list) or not all(
            isinstance(item, Mapping) for item in record
        ):
            raise TypeError("ExecuteStatement record is not a list of fields")
        rows.append(record)
    return rows


def _long(value: Field) -> int:
    """Reads a ``longValue`` field."""
    number = value.get("longValue")
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError(f"expected longValue, got {dict(value)}")
    return number


def _double(value: Field) -> float:
    """Reads a ``doubleValue`` field, accepting an integral ``longValue``."""
    number = value.get("doubleValue", value.get("longValue"))
    if isinstance(number, bool) or not isinstance(number, (int, float)):
        raise TypeError(f"expected doubleValue, got {dict(value)}")
    return float(number)


def _string(value: Field) -> str:
    """Reads a ``stringValue`` field."""
    text = value.get("stringValue")
    if not isinstance(text, str):
        raise TypeError(f"expected stringValue, got {dict(value)}")
    return text
