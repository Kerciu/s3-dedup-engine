"""Tests for ImageDedupService.ProcessImageStream with test doubles."""

from __future__ import annotations

import io
import json
import struct
import warnings
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator, List, Tuple, cast

import grpc
import pytest
from PIL import Image

from const.grpc import AI_EVENTS_PATH_ENV
from const.pg import STATUS_DUPLICATE_REJECTED
from const.sscd import EMBEDDING_DIMENSIONS
from db import DedupOutcome, EmbeddingRepository
from embeddings.sscd import SscdEmbedder
from main import ImageDedupService
from pb import dedup_pb2, dedup_pb2_grpc
from quality.score import QualityScorer
from tests.conftest import (
    Aborted,
    FakeRepository,
    FakeScriptModule,
    FakeServicerContext,
    NamedJpeg,
)

FakeEmbedder = Tuple[SscdEmbedder, FakeScriptModule]
THRESHOLD = 0.6


def chunks(
    key: str, payload: bytes, threshold: float = THRESHOLD, size: int = 4096
) -> Iterator[dedup_pb2.ImageChunk]:
    """Splits payload like the gateway: metadata only in the first message."""
    parts = [payload[i : i + size] for i in range(0, len(payload), size)] or [b""]
    for index, part in enumerate(parts):
        if index == 0:
            yield dedup_pb2.ImageChunk(
                image_key=key,
                total_size=len(payload),
                threshold=threshold,
                data=part,
            )
        else:
            yield dedup_pb2.ImageChunk(data=part)


def service(
    repository: FakeRepository, embedder: SscdEmbedder, scorer: QualityScorer
) -> ImageDedupService:
    return ImageDedupService(cast(EmbeddingRepository, repository), embedder, scorer)


def call(
    svc: ImageDedupService, stream: Iterator[dedup_pb2.ImageChunk]
) -> dedup_pb2.ProcessImageResponse:
    context = FakeServicerContext()
    return svc.ProcessImageStream(stream, cast(grpc.ServicerContext, context))


def test_stream_returns_status_distance_and_quality(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
) -> None:
    fake_repository.outcome = DedupOutcome(STATUS_DUPLICATE_REJECTED, 0.12, "kept.jpg")
    embedder, _ = fake_embedder
    payload = jpeg("hd").getvalue()

    response = call(
        service(fake_repository, embedder, scorer), chunks("a.jpg", payload)
    )

    assert response.status == STATUS_DUPLICATE_REJECTED
    assert response.image_key == "a.jpg"
    assert response.existing_image_key == "kept.jpg"
    assert response.distance == pytest.approx(0.12)
    assert 0.0 < response.quality_score <= 1.0
    key, dims, quality = fake_repository.resolved[0]
    assert (key, dims) == ("a.jpg", EMBEDDING_DIMENSIONS)
    assert quality == pytest.approx(response.quality_score)


def test_threshold_from_first_chunk_reaches_repository(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
) -> None:
    embedder, _ = fake_embedder
    stream = chunks("a.jpg", jpeg("sd").getvalue(), threshold=0.37)
    call(service(fake_repository, embedder, scorer), stream)
    assert fake_repository.thresholds == [pytest.approx(0.37)]


def test_missing_key_aborts_invalid_argument(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
) -> None:
    embedder, _ = fake_embedder
    with pytest.raises(Aborted) as aborted:
        call(service(fake_repository, embedder, scorer), chunks("", jpeg("sd").read()))
    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT
    assert fake_repository.resolved == []


def test_empty_stream_aborts_invalid_argument(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
) -> None:
    embedder, _ = fake_embedder
    with pytest.raises(Aborted) as aborted:
        call(service(fake_repository, embedder, scorer), chunks("a.jpg", b""))
    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT
    assert fake_repository.resolved == []


def test_stream_appends_ai_event_when_path_set(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = tmp_path / "ai-events.jsonl"
    monkeypatch.setenv(AI_EVENTS_PATH_ENV, str(events))
    embedder, _ = fake_embedder

    call(service(fake_repository, embedder, scorer), chunks("a.jpg", jpeg("sd").read()))

    lines = events.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert event["image_key"] == "a.jpg"
    assert set(event) == {
        "image_key",
        "status",
        "distance",
        "existing_image_key",
        "quality_score",
        "score_ms",
        "embed_ms",
        "resolve_ms",
        "torch_threads",
    }
    assert event["torch_threads"] >= 1


def test_stream_over_a_real_grpc_channel(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
) -> None:
    embedder, _ = fake_embedder
    payload = jpeg("hd").getvalue()
    with ThreadPoolExecutor(max_workers=2) as pool:
        server = grpc.server(pool)
        dedup_pb2_grpc.add_ImageDedupServiceServicer_to_server(
            service(fake_repository, embedder, scorer), server
        )
        port = server.add_insecure_port("127.0.0.1:0")
        server.start()
        try:
            with grpc.insecure_channel(f"127.0.0.1:{port}") as channel:
                stub = dedup_pb2_grpc.ImageDedupServiceStub(channel)
                response = stub.ProcessImageStream(chunks("a.jpg", payload))
                with pytest.raises(grpc.RpcError) as failed:
                    stub.ProcessImageStream(chunks("", payload))
        finally:
            server.stop(None)
    assert response.image_key == "a.jpg"
    assert cast(grpc.Call, failed.value).code() == grpc.StatusCode.INVALID_ARGUMENT
    received: List[str] = [key for key, _, _ in fake_repository.resolved]
    assert received == ["a.jpg"]


def png_with_header_size(width: int, height: int) -> bytes:
    """A 1x1 PNG whose IHDR claims width x height."""
    buffer = io.BytesIO()
    Image.new("L", (1, 1)).save(buffer, format="PNG")
    data = bytearray(buffer.getvalue())
    data[16:24] = struct.pack(">II", width, height)
    data[29:33] = struct.pack(">I", zlib.crc32(bytes(data[12:29])))
    return bytes(data)


@pytest.mark.parametrize(
    "payload",
    [
        b"definitely not an image" * 10,  # unidentified
        png_with_header_size(8000, 7000),  # over the limit: InvalidImage
        png_with_header_size(20000, 20000),  # Pillow's DecompressionBombError
    ],
    ids=["garbage", "over-limit", "bomb"],
)
def test_undecodable_image_aborts_invalid_argument(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    payload: bytes,
) -> None:
    embedder, _ = fake_embedder
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        with pytest.raises(Aborted) as aborted:
            call(service(fake_repository, embedder, scorer), chunks("a.png", payload))
    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT
    assert fake_repository.resolved == []


def test_truncated_jpeg_aborts_invalid_argument(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
) -> None:
    embedder, _ = fake_embedder
    payload = jpeg("hd").getvalue()
    cut = payload[: len(payload) // 2]
    with pytest.raises(Aborted) as aborted:
        call(service(fake_repository, embedder, scorer), chunks("a.jpg", cut))
    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT


def test_stream_shorter_than_declared_aborts_invalid_argument(
    fake_repository: FakeRepository,
    fake_embedder: FakeEmbedder,
    scorer: QualityScorer,
    jpeg: NamedJpeg,
) -> None:
    embedder, _ = fake_embedder
    payload = jpeg("sd").getvalue()
    stream = [
        dedup_pb2.ImageChunk(
            image_key="a.jpg",
            total_size=len(payload) + 100,
            threshold=THRESHOLD,
            data=payload,
        )
    ]
    with pytest.raises(Aborted) as aborted:
        call(service(fake_repository, embedder, scorer), iter(stream))
    assert aborted.value.code == grpc.StatusCode.INVALID_ARGUMENT
    assert "declared" in aborted.value.details
