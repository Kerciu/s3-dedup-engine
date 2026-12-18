"""AWS Lambda entry point of ai-worker-fn: dedup-semantic SQS records in, verdicts out.

Each SQS record carries a SemanticRequest from gateway-fn. The image is read
from S3, scored and embedded in the same order as
``ImageDedupService.ProcessImageStream``, decided at most once through the
RDS Data API, and the SemanticResult is sent to the results queue. Records
that fail are listed in ``batchItemFailures``, so SQS redelivers only those.
"""

from __future__ import annotations

import functools
import io
import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from typing import (
    ClassVar,
    Dict,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Tuple,
)

import boto3

from const.grpc import SPOOL_MAX_BYTES
from const.lambda_fn import (
    LAMBDA_CONCURRENT_IMAGES,
    LAMBDA_DB_CLUSTER_ARN_ENV,
    LAMBDA_DB_NAME_ENV,
    LAMBDA_DB_SECRET_ARN_ENV,
    LAMBDA_FUNCTION_NAME_ENV,
    LAMBDA_RESULTS_QUEUE_URL_ENV,
)
from data_api import DataApiRepository, data_api_client
from db import DedupOutcome
from embeddings.sscd import (
    SscdEmbedder,
    configure_threads,
    current_threads,
    get_embedder,
)
from events import append_event
from imaging import DECODE_ERRORS
from logger import get_logger, resolve_level
from quality.score import QualityScorer, get_scorer

log = get_logger()

LambdaEvent = Mapping[str, object]
SqsRecord = Mapping[str, object]
BatchItemFailure = Dict[str, str]
BatchResponse = Dict[str, List[BatchItemFailure]]


class RejectedRecord(ValueError):
    """A record that cannot succeed: a malformed body or bytes that are no image."""


class ObjectStore(Protocol):
    """The S3 call the worker makes, as boto3 exposes it."""

    def download_fileobj(self, **kwargs: object) -> None: ...


class QueueSender(Protocol):
    """The SQS call the worker makes, as boto3 exposes it."""

    def send_message(self, **kwargs: object) -> Mapping[str, object]: ...


class DecisionRepository(Protocol):
    """The part of DataApiRepository the handler uses."""

    def init_schema(self) -> None: ...

    def resolve_once(
        self,
        idempotency_key: str,
        image_key: str,
        embedding: Sequence[float],
        quality_score: float,
        max_distance: float,
    ) -> DedupOutcome: ...


@dataclass(frozen=True)
class SemanticRequest:
    """dedup-semantic message body, as gateway-fn's SemanticRequest marshals it."""

    REQUIRED: ClassVar[Tuple[str, ...]] = (
        "bucket",
        "key",
        "file_name",
        "idempotency_key",
    )

    bucket: str
    key: str
    file_name: str
    sequencer: str
    idempotency_key: str
    size_bytes: int
    width: int
    height: int
    chunk_hash: str
    full_hash: str
    threshold: float

    @classmethod
    def from_json(cls, body: str) -> SemanticRequest:
        """Parses and type-checks a message body, rejecting missing fields."""
        try:
            payload: object = json.loads(body)
        except json.JSONDecodeError as exc:
            raise RejectedRecord(f"body is not JSON: {exc}") from exc
        if not isinstance(payload, dict):
            raise RejectedRecord("body is not a JSON object")
        request = cls(
            bucket=_text(payload, "bucket"),
            key=_text(payload, "key"),
            file_name=_text(payload, "file_name"),
            sequencer=_text(payload, "sequencer"),
            idempotency_key=_text(payload, "idempotency_key"),
            size_bytes=_integer(payload, "size_bytes"),
            width=_integer(payload, "width"),
            height=_integer(payload, "height"),
            chunk_hash=_text(payload, "chunk_hash"),
            full_hash=_text(payload, "full_hash"),
            threshold=_number(payload, "threshold"),
        )
        empty = [name for name in cls.REQUIRED if not getattr(request, name)]
        if empty:
            raise RejectedRecord(f"empty fields: {', '.join(empty)}")
        return request


@dataclass(frozen=True)
class SemanticResult:
    """dedup-results message: every request field plus the verdict, flat."""

    request: SemanticRequest
    status: str
    distance: float
    quality_score: float
    existing_image_key: str

    def to_json(self) -> str:
        """Encodes the message with gateway-fn's SemanticResult field names."""
        body: Dict[str, object] = {
            **asdict(self.request),
            "status": self.status,
            "distance": self.distance,
            "quality_score": self.quality_score,
            "existing_image_key": self.existing_image_key,
        }
        return json.dumps(body, separators=(",", ":"))


@dataclass(frozen=True)
class SemanticWorker:
    """Decides dedup-semantic records one by one and publishes the verdicts."""

    SPOOL_MAX_BYTES: ClassVar[int] = SPOOL_MAX_BYTES

    repository: DecisionRepository
    embedder: SscdEmbedder
    scorer: QualityScorer
    s3: ObjectStore
    sqs: QueueSender
    results_queue_url: str

    def handle(self, event: LambdaEvent) -> BatchResponse:
        """Processes every record and reports the failed ones by messageId."""
        failures: List[BatchItemFailure] = []
        for record in _sqs_records(event):
            message_id = _message_id(record)
            try:
                self.process(message_id, _body(record))
            except RejectedRecord as exc:
                log.warning("rejected record %s: %s", message_id, exc)
                failures.append({"itemIdentifier": message_id})
            except Exception:
                log.exception("record %s failed", message_id)
                failures.append({"itemIdentifier": message_id})
        return {"batchItemFailures": failures}

    def process(self, message_id: str, body: str) -> SemanticResult:
        """Scores, embeds and resolves one image, then sends its result."""
        request = SemanticRequest.from_json(body)
        with tempfile.SpooledTemporaryFile(max_size=self.SPOOL_MAX_BYTES) as buffer:
            download_started = time.perf_counter()
            self.s3.download_fileobj(
                Bucket=request.bucket, Key=request.key, Fileobj=buffer
            )
            download_ms = (time.perf_counter() - download_started) * 1000
            received = buffer.seek(0, io.SEEK_END)
            if received == 0:
                raise RejectedRecord(f"s3://{request.bucket}/{request.key} is empty")
            log.info(
                "received s3://%s/%s bytes=%d declared=%d spilled=%s",
                request.bucket,
                request.key,
                received,
                request.size_bytes,
                bool(getattr(buffer, "_rolled", False)),
            )
            try:
                score_started = time.perf_counter()
                quality = self.scorer.score(buffer)
                score_ms = (time.perf_counter() - score_started) * 1000
                embed_started = time.perf_counter()
                embedding = self.embedder.embed(buffer)
                embed_ms = (time.perf_counter() - embed_started) * 1000
            except DECODE_ERRORS as exc:
                raise RejectedRecord(
                    f"cannot decode image {request.file_name}: {exc}"
                ) from exc

        log.info(
            "quality key=%s total=%.4f resolution=%.4f sharpness=%.4f contrast=%.4f",
            request.file_name,
            quality.total,
            quality.resolution,
            quality.sharpness,
            quality.contrast,
        )

        resolve_started = time.perf_counter()
        outcome = self.repository.resolve_once(
            request.idempotency_key,
            request.file_name,
            embedding,
            quality.total,
            request.threshold,
        )
        resolve_ms = (time.perf_counter() - resolve_started) * 1000

        result = SemanticResult(
            request=request,
            status=outcome.status,
            distance=outcome.distance,
            quality_score=quality.total,
            existing_image_key=outcome.existing_image_key,
        )
        self.sqs.send_message(
            QueueUrl=self.results_queue_url, MessageBody=result.to_json()
        )

        event: Dict[str, object] = {
            "message_id": message_id,
            "idempotency_key": request.idempotency_key,
            "image_key": request.file_name,
            "status": outcome.status,
            "distance": outcome.distance,
            "existing_image_key": outcome.existing_image_key,
            "quality_score": quality.total,
            "download_ms": round(download_ms, 3),
            "score_ms": round(score_ms, 3),
            "embed_ms": round(embed_ms, 3),
            "resolve_ms": round(resolve_ms, 3),
            "torch_threads": current_threads(),
        }
        append_event(event)
        log.info("dedup decision %s", json.dumps(event, separators=(",", ":")))
        return result


@dataclass(frozen=True)
class LambdaConfig:
    """Function configuration read from the environment."""

    ENV_NAMES: ClassVar[Tuple[str, ...]] = (
        LAMBDA_DB_CLUSTER_ARN_ENV,
        LAMBDA_DB_SECRET_ARN_ENV,
        LAMBDA_DB_NAME_ENV,
        LAMBDA_RESULTS_QUEUE_URL_ENV,
    )

    cluster_arn: str
    secret_arn: str
    database: str
    results_queue_url: str

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> LambdaConfig:
        """Reads the four variables, failing with the names of the missing ones."""
        env = os.environ if environ is None else environ
        values = {name: env.get(name, "").strip() for name in cls.ENV_NAMES}
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise RuntimeError(
                f"ai-worker-fn is missing environment variables: {', '.join(missing)}"
            )
        return cls(
            cluster_arn=values[LAMBDA_DB_CLUSTER_ARN_ENV],
            secret_arn=values[LAMBDA_DB_SECRET_ARN_ENV],
            database=values[LAMBDA_DB_NAME_ENV],
            results_queue_url=values[LAMBDA_RESULTS_QUEUE_URL_ENV],
        )


@functools.cache
def prepare_runtime() -> SscdEmbedder:
    """Sets the log level and torch threads and loads the SSCD weights, once.

    Only local work: the weights are baked into the image and the Hugging
    Face hub is offline, so this is safe to run in the INIT phase.
    """
    log.setLevel(resolve_level())
    threads = configure_threads(LAMBDA_CONCURRENT_IMAGES)
    embedder = get_embedder()
    embedder.load()
    log.info("sscd model loaded, torch intra-op threads=%d", threads)
    return embedder


@functools.cache
def get_worker() -> SemanticWorker:
    """Builds the worker once per execution environment, on the first invocation.

    The Data API client and the schema check stay out of the INIT phase, so a
    SnapStart snapshot holds no network state. An exception is not cached:
    a failed ``init_schema`` is retried by the next invocation.
    """
    config = LambdaConfig.from_env()
    embedder = prepare_runtime()
    repository = DataApiRepository(
        config.cluster_arn, config.secret_arn, config.database, data_api_client()
    )
    repository.init_schema()
    log.info("pgvector schema ready")
    return SemanticWorker(
        repository=repository,
        embedder=embedder,
        scorer=get_scorer(),
        s3=boto3.client("s3"),
        sqs=boto3.client("sqs"),
        results_queue_url=config.results_queue_url,
    )


def handler(event: LambdaEvent, context: object) -> BatchResponse:
    """Lambda entry point (``CMD ["lambda_handler.handler"]``)."""
    return get_worker().handle(event)


def _sqs_records(event: LambdaEvent) -> List[SqsRecord]:
    """Returns the event's SQS records, failing on a malformed event."""
    records = event.get("Records", [])
    if not isinstance(records, list) or not all(
        isinstance(record, Mapping) for record in records
    ):
        raise ValueError("event Records is not a list of objects")
    return records


def _message_id(record: SqsRecord) -> str:
    """Returns the record's messageId, which batchItemFailures must name."""
    message_id = record.get("messageId")
    if not isinstance(message_id, str) or not message_id:
        raise ValueError("SQS record has no messageId")
    return message_id


def _body(record: SqsRecord) -> str:
    """Returns the record's message body."""
    body = record.get("body")
    if not isinstance(body, str):
        raise RejectedRecord("SQS record has no body")
    return body


def _field(payload: Mapping[str, object], name: str) -> object:
    """Returns one body field, rejecting the record when it is absent."""
    if name not in payload:
        raise RejectedRecord(f"missing field {name}")
    return payload[name]


def _text(payload: Mapping[str, object], name: str) -> str:
    """Reads a string field."""
    value = _field(payload, name)
    if not isinstance(value, str):
        raise RejectedRecord(f"field {name} is not a string")
    return value


def _integer(payload: Mapping[str, object], name: str) -> int:
    """Reads an integer field."""
    value = _field(payload, name)
    if isinstance(value, bool) or not isinstance(value, int):
        raise RejectedRecord(f"field {name} is not an integer")
    return value


def _number(payload: Mapping[str, object], name: str) -> float:
    """Reads a numeric field, accepting an integral JSON number."""
    value = _field(payload, name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RejectedRecord(f"field {name} is not a number")
    return float(value)


if os.environ.get(LAMBDA_FUNCTION_NAME_ENV):
    # INIT phase in Lambda or the Runtime Interface Emulator: import torch and
    # load the weights now, so a SnapStart snapshot already contains them.
    prepare_runtime()
