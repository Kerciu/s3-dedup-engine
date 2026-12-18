"""Tests for the ai-worker-fn Lambda handler with S3, SQS and repository fakes."""

from __future__ import annotations

import json
import warnings
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

import pytest
from PIL import Image

import lambda_handler
from const.pg import STATUS_DUPLICATE_REJECTED, STATUS_INSERTED, STATUS_REPLACED
from const.sscd import EMBEDDING_DIMENSIONS
from db import DedupOutcome
from embeddings.sscd import SscdEmbedder
from lambda_handler import (
    BatchResponse,
    LambdaConfig,
    LambdaEvent,
    SemanticWorker,
)
from quality.score import QualityScorer
from tests.conftest import FakeScriptModule, NamedJpeg
from tests.test_service import png_with_header_size

FakeEmbedder = Tuple[SscdEmbedder, FakeScriptModule]

BUCKET = "dedup-bucket"
QUEUE_URL = "https://sqs.eu-central-1.amazonaws.com/123456789012/dedup-results"
RESULT_FIELDS = {
    "bucket",
    "key",
    "file_name",
    "sequencer",
    "idempotency_key",
    "size_bytes",
    "width",
    "height",
    "chunk_hash",
    "full_hash",
    "threshold",
    "status",
    "distance",
    "quality_score",
    "existing_image_key",
}


class NoSuchKey(Exception):
    """Stands in for botocore's ClientError on a missing object."""


@dataclass
class FakeS3:
    """Serves objects from memory through download_fileobj."""

    objects: Dict[str, bytes] = field(default_factory=dict)
    downloads: List[Tuple[str, str]] = field(default_factory=list, init=False)

    def put(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def download_fileobj(self, **kwargs: object) -> None:
        bucket, key, target = kwargs["Bucket"], kwargs["Key"], kwargs["Fileobj"]
        assert isinstance(bucket, str) and isinstance(key, str)
        self.downloads.append((bucket, key))
        if bucket != BUCKET or key not in self.objects:
            raise NoSuchKey(f"s3://{bucket}/{key}")
        write = getattr(target, "write")
        write(self.objects[key])


@dataclass
class FakeSqs:
    """Records sent messages; fails for bodies naming a poisoned file."""

    fail_for: Optional[str] = None
    sent: List[Tuple[str, str]] = field(default_factory=list, init=False)

    def send_message(self, **kwargs: object) -> Mapping[str, object]:
        queue_url, body = kwargs["QueueUrl"], kwargs["MessageBody"]
        assert isinstance(queue_url, str) and isinstance(body, str)
        if self.fail_for is not None and self.fail_for in body:
            raise RuntimeError("sqs unavailable")
        self.sent.append((queue_url, body))
        return {"MessageId": f"out-{len(self.sent)}"}

    def bodies(self) -> List[Dict[str, object]]:
        decoded: List[Dict[str, object]] = []
        for _, body in self.sent:
            value = json.loads(body)
            assert isinstance(value, dict)
            decoded.append(value)
        return decoded


@dataclass(frozen=True)
class Resolved:
    """One resolve_once call."""

    idempotency_key: str
    image_key: str
    dimensions: int
    quality_score: float
    max_distance: float


@dataclass
class FakeDecisions:
    """DataApiRepository double: an outcome per image key, errors on demand."""

    outcomes: Dict[str, DedupOutcome] = field(default_factory=dict)
    fail_for: Optional[str] = None
    schema_calls: int = field(default=0, init=False)
    schema_error: Optional[Exception] = None
    calls: List[Resolved] = field(default_factory=list, init=False)

    def init_schema(self) -> None:
        self.schema_calls += 1
        if self.schema_error is not None:
            error, self.schema_error = self.schema_error, None
            raise error

    def resolve_once(
        self,
        idempotency_key: str,
        image_key: str,
        embedding: Sequence[float],
        quality_score: float,
        max_distance: float,
    ) -> DedupOutcome:
        if image_key == self.fail_for:
            raise RuntimeError("data api unavailable")
        self.calls.append(
            Resolved(
                idempotency_key, image_key, len(embedding), quality_score, max_distance
            )
        )
        return self.outcomes.get(image_key, DedupOutcome(STATUS_INSERTED, 1.0, ""))


@dataclass
class Harness:
    """A worker wired to the fakes, plus helpers to build SQS events."""

    worker: SemanticWorker
    s3: FakeS3
    sqs: FakeSqs
    decisions: FakeDecisions

    def request(self, name: str, data: bytes, **overrides: object) -> str:
        """Stores incoming/<name> and returns the gateway-fn message body."""
        key = f"incoming/{name}"
        self.s3.put(key, data)
        body: Dict[str, object] = {
            "bucket": BUCKET,
            "key": key,
            "file_name": name,
            "sequencer": "0A1B2C",
            "idempotency_key": f"{BUCKET}/{key}/0A1B2C",
            "size_bytes": len(data),
            "width": 1920,
            "height": 1080,
            "chunk_hash": "c" * 64,
            "full_hash": "f" * 64,
            "threshold": 0.6,
        }
        body.update(overrides)
        return json.dumps(body)

    def run(self, *bodies: Tuple[str, str]) -> BatchResponse:
        event: LambdaEvent = {
            "Records": [
                {"messageId": message_id, "body": body, "eventSource": "aws:sqs"}
                for message_id, body in bodies
            ]
        }
        return self.worker.handle(event)


@pytest.fixture
def harness(fake_embedder: FakeEmbedder, scorer: QualityScorer) -> Harness:
    embedder, _ = fake_embedder
    s3, sqs, decisions = FakeS3(), FakeSqs(), FakeDecisions()
    worker = SemanticWorker(decisions, embedder, scorer, s3, sqs, QUEUE_URL)
    return Harness(worker, s3, sqs, decisions)


def failed_ids(response: BatchResponse) -> List[str]:
    return [item["itemIdentifier"] for item in response["batchItemFailures"]]


@pytest.mark.parametrize(
    "outcome",
    [
        DedupOutcome(STATUS_INSERTED, 1.0, ""),
        DedupOutcome(STATUS_DUPLICATE_REJECTED, 0.12, "kept.jpg"),
        DedupOutcome(STATUS_REPLACED, 0.08, "worse.jpg"),
    ],
    ids=["inserted", "duplicate_rejected", "replaced"],
)
def test_status_maps_into_result_with_request_echoed(
    harness: Harness, scorer: QualityScorer, jpeg: NamedJpeg, outcome: DedupOutcome
) -> None:
    payload = jpeg("hd").getvalue()
    harness.decisions.outcomes["a.jpg"] = outcome
    body = harness.request("a.jpg", payload)

    response = harness.run(("m-1", body))

    assert response == {"batchItemFailures": []}
    assert [url for url, _ in harness.sqs.sent] == [QUEUE_URL]
    [result] = harness.sqs.bodies()
    assert set(result) == RESULT_FIELDS
    request = json.loads(body)
    assert {name: result[name] for name in request} == request
    assert result["status"] == outcome.status
    assert result["distance"] == pytest.approx(outcome.distance)
    assert result["existing_image_key"] == outcome.existing_image_key
    expected_quality = scorer.score(jpeg("hd")).total
    assert result["quality_score"] == pytest.approx(expected_quality)
    [call] = harness.decisions.calls
    assert call.idempotency_key == request["idempotency_key"]
    assert call.image_key == "a.jpg"
    assert call.dimensions == EMBEDDING_DIMENSIONS
    assert call.quality_score == pytest.approx(expected_quality)
    assert call.max_distance == 0.6
    assert harness.s3.downloads == [(BUCKET, "incoming/a.jpg")]


def test_bad_records_fail_alone(harness: Harness, jpeg: NamedJpeg) -> None:
    good = jpeg("sd").getvalue()
    harness.decisions.fail_for = "repo.jpg"
    bodies = [
        ("ok-1", harness.request("one.jpg", good)),
        ("garbage", harness.request("garbage.jpg", b"not an image" * 20)),
        ("over-limit", harness.request("big.png", png_with_header_size(8000, 7000))),
        ("repo-error", harness.request("repo.jpg", good)),
        ("ok-2", harness.request("two.jpg", good)),
    ]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        response = harness.run(*bodies)

    assert failed_ids(response) == ["garbage", "over-limit", "repo-error"]
    assert [body["file_name"] for body in harness.sqs.bodies()] == [
        "one.jpg",
        "two.jpg",
    ]
    assert [call.image_key for call in harness.decisions.calls] == [
        "one.jpg",
        "two.jpg",
    ]


@pytest.mark.parametrize(
    "body",
    [
        "{not json",
        "[1, 2]",
        json.dumps({"bucket": BUCKET, "key": "incoming/x.jpg"}),
    ],
    ids=["not-json", "not-object", "missing-fields"],
)
def test_malformed_body_is_a_batch_item_failure(
    harness: Harness, jpeg: NamedJpeg, body: str
) -> None:
    good = harness.request("ok.jpg", jpeg("tiny").getvalue())

    response = harness.run(("bad", body), ("ok", good))

    assert failed_ids(response) == ["bad"]
    assert len(harness.sqs.sent) == 1


@pytest.mark.parametrize(
    "overrides",
    [{"file_name": ""}, {"threshold": "0.6"}, {"width": 1.5}, {"size_bytes": True}],
    ids=["empty-name", "string-threshold", "float-width", "bool-size"],
)
def test_badly_typed_fields_are_rejected(
    harness: Harness, jpeg: NamedJpeg, overrides: Dict[str, object]
) -> None:
    body = harness.request("x.jpg", jpeg("tiny").getvalue(), **overrides)

    assert failed_ids(harness.run(("bad", body))) == ["bad"]
    assert harness.decisions.calls == []


def test_missing_or_empty_object_fails_the_record(harness: Harness) -> None:
    empty = harness.request("empty.jpg", b"")
    missing = harness.request("gone.jpg", b"x")
    del harness.s3.objects["incoming/gone.jpg"]

    response = harness.run(("empty", empty), ("gone", missing))

    assert failed_ids(response) == ["empty", "gone"]
    assert harness.sqs.sent == []


def test_failed_result_send_fails_the_record(harness: Harness, jpeg: NamedJpeg) -> None:
    harness.sqs.fail_for = "lost.jpg"
    payload = jpeg("tiny").getvalue()

    response = harness.run(
        ("lost", harness.request("lost.jpg", payload)),
        ("kept", harness.request("kept.jpg", payload)),
    )

    assert failed_ids(response) == ["lost"]
    assert [body["file_name"] for body in harness.sqs.bodies()] == ["kept.jpg"]


def test_event_without_records_reports_nothing(harness: Harness) -> None:
    assert harness.worker.handle({}) == {"batchItemFailures": []}


def test_config_names_every_missing_variable() -> None:
    with pytest.raises(RuntimeError) as missing:
        LambdaConfig.from_env({"DB_NAME": "dedup", "DB_SECRET_ARN": "  "})
    message = str(missing.value)
    for name in ("DB_CLUSTER_ARN", "DB_SECRET_ARN", "RESULTS_QUEUE_URL"):
        assert name in message
    assert "DB_NAME" not in message


@pytest.fixture
def cold_start(
    monkeypatch: pytest.MonkeyPatch, fake_embedder: FakeEmbedder
) -> Iterator[FakeDecisions]:
    """Patches the AWS clients so get_worker builds against fakes."""
    embedder, _ = fake_embedder
    decisions = FakeDecisions()
    built: List[Tuple[str, str, str]] = []

    def repository(
        cluster: str, secret: str, database: str, _client: object
    ) -> FakeDecisions:
        built.append((cluster, secret, database))
        return decisions

    clients: Dict[str, object] = {"s3": FakeS3(), "sqs": FakeSqs()}
    monkeypatch.setattr(lambda_handler, "DataApiRepository", repository)
    monkeypatch.setattr(lambda_handler, "data_api_client", lambda: object())
    monkeypatch.setattr(lambda_handler.boto3, "client", clients.__getitem__)
    monkeypatch.setattr(lambda_handler, "prepare_runtime", lambda: embedder)
    for name, value in {
        "DB_CLUSTER_ARN": "arn:aws:rds:eu-central-1:1:cluster:dedup",
        "DB_SECRET_ARN": "arn:aws:secretsmanager:eu-central-1:1:secret:dedup",
        "DB_NAME": "dedup",
        "RESULTS_QUEUE_URL": QUEUE_URL,
    }.items():
        monkeypatch.setenv(name, value)
    lambda_handler.get_worker.cache_clear()
    yield decisions
    lambda_handler.get_worker.cache_clear()
    assert all(entry[2] == "dedup" for entry in built)


def test_worker_and_schema_are_built_once_per_environment(
    cold_start: FakeDecisions,
) -> None:
    first = lambda_handler.handler({"Records": []}, None)
    second = lambda_handler.handler({"Records": []}, None)

    assert first == second == {"batchItemFailures": []}
    assert cold_start.schema_calls == 1
    worker = lambda_handler.get_worker()
    assert worker.results_queue_url == QUEUE_URL
    assert cold_start.schema_calls == 1


def test_failed_schema_init_is_retried_next_invocation(
    cold_start: FakeDecisions,
) -> None:
    cold_start.schema_error = RuntimeError("cluster resuming")

    with pytest.raises(RuntimeError):
        lambda_handler.handler({"Records": []}, None)
    assert lambda_handler.handler({"Records": []}, None) == {"batchItemFailures": []}
    assert cold_start.schema_calls == 2
