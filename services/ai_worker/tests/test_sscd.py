"""Tests for SSCD preprocessing and descriptor normalization."""

from __future__ import annotations

import hashlib
import io
import math
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import pytest
import torch
from PIL import Image

from const.sscd import (
    EMBEDDING_DIMENSIONS,
    SSCD_INPUT_SHORTEST_SIDE,
    SSCD_MODEL_FILENAME,
    SSCD_NORMALIZE_MEAN,
    SSCD_NORMALIZE_STD,
    SSCD_REPO_ID,
    SSCD_REVISION,
    SSCD_THREADS_ENV,
    SSCD_WEIGHTS_SHA256,
)
from embeddings import sscd
from embeddings.sscd import (
    SscdEmbedder,
    configure_threads,
    current_threads,
    get_embedder,
    torch_threads_for,
)
from tests.conftest import FakeScriptModule

NamedJpeg = Callable[[str], io.BytesIO]
FakeEmbedder = Tuple[SscdEmbedder, FakeScriptModule]


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        ((1920, 1080), (512, 288)),
        ((1080, 1920), (288, 512)),
        ((288, 288), (288, 288)),
        ((144, 144), (288, 288)),
    ],
)
def test_target_size_scales_shortest_side(
    size: Tuple[int, int], expected: Tuple[int, int]
) -> None:
    assert SscdEmbedder._target_size(size) == expected


def test_target_size_preserves_aspect_ratio() -> None:
    width, height = SscdEmbedder._target_size((1600, 900))
    assert min(width, height) == SSCD_INPUT_SHORTEST_SIDE
    assert width / height == pytest.approx(1600 / 900, rel=1e-2)


def test_target_size_rejects_empty_images() -> None:
    with pytest.raises(ValueError):
        SscdEmbedder._target_size((0, 100))


def test_to_unit_norm_returns_unit_length() -> None:
    vector = torch.full((EMBEDDING_DIMENSIONS,), 3.0)
    assert float(SscdEmbedder._to_unit_norm(vector).norm()) == pytest.approx(1.0)


def test_to_unit_norm_rejects_wrong_dimensions() -> None:
    with pytest.raises(ValueError):
        SscdEmbedder._to_unit_norm(torch.zeros(7))


def test_to_unit_norm_survives_a_zero_vector() -> None:
    result = SscdEmbedder._to_unit_norm(torch.zeros(EMBEDDING_DIMENSIONS))
    assert not bool(torch.isnan(result).any())


def test_embed_returns_a_normalized_descriptor(
    fake_embedder: FakeEmbedder, jpeg: NamedJpeg
) -> None:
    embedder, _ = fake_embedder
    embedding = embedder.embed(jpeg("hd"))
    assert len(embedding) == EMBEDDING_DIMENSIONS
    assert all(isinstance(value, float) for value in embedding)
    norm = math.sqrt(sum(value * value for value in embedding))
    assert norm == pytest.approx(1.0, abs=1e-5)


def test_embed_feeds_an_nchw_batch_at_the_sscd_input_size(
    fake_embedder: FakeEmbedder, jpeg: NamedJpeg
) -> None:
    embedder, model = fake_embedder
    embedder.embed(jpeg("hd"))
    batch, channels, height, width = model.input_shapes[0]
    assert (batch, channels) == (1, 3)
    assert min(height, width) == SSCD_INPUT_SHORTEST_SIDE


def test_embed_rewinds_a_consumed_buffer(
    fake_embedder: FakeEmbedder, jpeg: NamedJpeg
) -> None:
    embedder, _ = fake_embedder
    buffer = jpeg("hd")
    buffer.read()
    assert len(embedder.embed(buffer)) == EMBEDDING_DIMENSIONS


def test_model_is_loaded_once_and_cached(fake_embedder: FakeEmbedder) -> None:
    embedder, model = fake_embedder
    assert embedder.load() is model
    assert embedder.load() is model
    assert model.load_calls == 1


def test_preprocess_normalizes_away_from_raw_pixel_range(
    fake_embedder: FakeEmbedder, jpeg: NamedJpeg
) -> None:
    embedder, _ = fake_embedder
    batch = embedder._preprocess(jpeg("hd"))
    assert batch.dtype == torch.float32
    assert float(batch.min()) < 0.0


def test_embedder_singleton_is_shared() -> None:
    assert get_embedder() is get_embedder()


def _stub_hub(
    monkeypatch: pytest.MonkeyPatch, weights: Path
) -> Tuple[Dict[str, object], List[str]]:
    """Points hf_hub_download at a local file and torch.jit.load at a fake."""
    hub_kwargs: Dict[str, object] = {}
    loaded: List[str] = []

    def download(**kwargs: object) -> str:
        hub_kwargs.update(kwargs)
        return str(weights)

    def jit_load(path: str, map_location: str) -> FakeScriptModule:
        loaded.append(path)
        return FakeScriptModule()

    monkeypatch.setattr(sscd, "hf_hub_download", download)
    monkeypatch.setattr(sscd.torch.jit, "load", jit_load)
    return hub_kwargs, loaded


def test_load_model_pins_the_hub_revision_and_checks_the_digest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"pinned weights")
    hub_kwargs, loaded = _stub_hub(monkeypatch, weights)
    embedder = SscdEmbedder(sha256=hashlib.sha256(b"pinned weights").hexdigest())

    embedder.load()

    assert hub_kwargs == {
        "repo_id": SSCD_REPO_ID,
        "filename": SSCD_MODEL_FILENAME,
        "revision": SSCD_REVISION,
    }
    assert loaded == [str(weights)]


def test_load_model_rejects_weights_with_another_digest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    weights = tmp_path / "w.pt"
    weights.write_bytes(b"tampered weights")
    _, loaded = _stub_hub(monkeypatch, weights)

    with pytest.raises(RuntimeError, match="sha256"):
        SscdEmbedder().load()
    assert loaded == []


def test_default_digest_is_the_published_weights() -> None:
    assert SscdEmbedder().sha256 == SSCD_WEIGHTS_SHA256
    assert len(SSCD_REVISION) == 40


@pytest.mark.parametrize(
    ("cpus", "concurrent", "override", "expected"),
    [
        (12, 4, None, 3),
        (6, 4, None, 1),
        (2, 4, None, 1),
        (12, 4, "", 3),
        (12, 4, "5", 5),
        (1, 4, "2", 2),
    ],
)
def test_torch_threads_split_cpus_between_concurrent_requests(
    cpus: int, concurrent: int, override: Optional[str], expected: int
) -> None:
    assert torch_threads_for(cpus, concurrent, override) == expected


@pytest.mark.parametrize("override", ["0", "-3", "many"])
def test_torch_threads_rejects_a_bad_override(override: str) -> None:
    with pytest.raises(ValueError):
        torch_threads_for(8, 4, override)


def test_configure_threads_applies_the_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = torch.get_num_threads()
    monkeypatch.setenv(SSCD_THREADS_ENV, "2")
    try:
        assert configure_threads(4) == 2
        assert current_threads() == 2
    finally:
        torch.set_num_threads(before)


def test_preprocess_puts_transparent_pixels_on_white(
    fake_embedder: FakeEmbedder,
) -> None:
    embedder, _ = fake_embedder
    buffer = io.BytesIO()
    Image.new("RGBA", (300, 300), (0, 0, 0, 0)).save(buffer, format="PNG")
    batch = embedder._preprocess(buffer)
    white = [(1.0 - m) / s for m, s in zip(SSCD_NORMALIZE_MEAN, SSCD_NORMALIZE_STD)]
    for channel, expected in enumerate(white):
        assert float(batch[0, channel].min()) == pytest.approx(expected, abs=1e-5)
        assert float(batch[0, channel].max()) == pytest.approx(expected, abs=1e-5)
