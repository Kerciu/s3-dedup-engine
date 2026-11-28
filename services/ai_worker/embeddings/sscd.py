"""SSCD TorchScript embedder producing L2-normalized copy-detection descriptors."""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass, field
from typing import IO, ClassVar, Final, List, Optional, Tuple

import numpy as np
import torch
from huggingface_hub import hf_hub_download
from PIL import Image

from const.sscd import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_EPSILON,
    SSCD_INPUT_SHORTEST_SIDE,
    SSCD_MODEL_FILENAME,
    SSCD_NORMALIZE_MEAN,
    SSCD_NORMALIZE_STD,
    SSCD_REPO_ID,
    SSCD_REVISION,
    SSCD_THREADS_ENV,
    SSCD_WEIGHTS_SHA256,
)
from imaging import check_size, flatten
from logger import get_logger

log = get_logger()


@dataclass
class SscdEmbedder:
    """Lazily loads the SSCD TorchScript graph and embeds images from file objects."""

    DIMENSIONS: ClassVar[int] = EMBEDDING_DIMENSIONS
    SHORTEST_SIDE: ClassVar[int] = SSCD_INPUT_SHORTEST_SIDE
    NORMALIZE_MEAN: ClassVar[Tuple[float, float, float]] = SSCD_NORMALIZE_MEAN
    NORMALIZE_STD: ClassVar[Tuple[float, float, float]] = SSCD_NORMALIZE_STD

    repo_id: str = SSCD_REPO_ID
    filename: str = SSCD_MODEL_FILENAME
    revision: str = SSCD_REVISION
    sha256: str = SSCD_WEIGHTS_SHA256
    _lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False
    )
    _model: Optional[torch.jit.ScriptModule] = field(
        default=None, init=False, repr=False
    )

    def load(self) -> torch.jit.ScriptModule:
        """Returns the cached TorchScript model, downloading and loading it once."""
        with self._lock:
            if self._model is None:
                self._model = self._load_model()
            return self._model

    def embed(self, file_obj: IO[bytes]) -> List[float]:
        """Returns the unit-norm SSCD embedding of the image held in file_obj."""
        batch = self._preprocess(file_obj)
        model = self.load()
        with torch.inference_mode():
            output = model(batch)
        vector = self._to_unit_norm(output.reshape(-1).to(torch.float32))
        return [float(value) for value in vector.tolist()]

    def _load_model(self) -> torch.jit.ScriptModule:
        """Fetches the pinned SSCD weights, checks their digest, loads on the CPU."""
        weights_path = hf_hub_download(
            repo_id=self.repo_id, filename=self.filename, revision=self.revision
        )
        digest = _file_sha256(weights_path)
        if digest != self.sha256:
            raise RuntimeError(
                f"sscd weights {weights_path} have sha256 {digest}, "
                f"expected {self.sha256}"
            )
        log.info(
            "loading sscd weights %s@%s sha256=%s",
            self.repo_id,
            self.revision[:12],
            digest[:12],
        )
        model: torch.jit.ScriptModule = torch.jit.load(weights_path, map_location="cpu")
        model.eval()
        return model

    def _preprocess(self, file_obj: IO[bytes]) -> torch.Tensor:
        """Builds a normalized NCHW batch resized to the SSCD shortest side."""
        file_obj.seek(0)
        with Image.open(file_obj) as image:
            check_size(image)
            rgb = flatten(image, "RGB")

        resized = rgb.resize(self._target_size(rgb.size), Image.Resampling.BILINEAR)
        pixels = np.asarray(resized, dtype=np.float32) / 255.0
        mean = np.asarray(self.NORMALIZE_MEAN, dtype=np.float32)
        std = np.asarray(self.NORMALIZE_STD, dtype=np.float32)
        normalized = (pixels - mean) / std
        batch: torch.Tensor = torch.from_numpy(normalized).permute(2, 0, 1).unsqueeze(0)
        return batch

    @classmethod
    def _target_size(cls, size: Tuple[int, int]) -> Tuple[int, int]:
        """Scales both sides so the shortest one matches the SSCD input size."""
        width, height = size
        shortest = min(width, height)
        if shortest <= 0:
            raise ValueError("image has a non-positive dimension")
        scale = cls.SHORTEST_SIDE / shortest
        return max(1, round(width * scale)), max(1, round(height * scale))

    @classmethod
    def _to_unit_norm(cls, vector: torch.Tensor) -> torch.Tensor:
        """Rescales the descriptor to unit L2 norm, guarding against a zero norm."""
        if vector.numel() != cls.DIMENSIONS:
            raise ValueError(
                f"expected {cls.DIMENSIONS} dimensions, got {vector.numel()}"
            )
        norm: torch.Tensor = vector.norm(p=2).clamp_min(EMBEDDING_EPSILON)
        unit: torch.Tensor = vector / norm
        return unit


def _file_sha256(path: str) -> str:
    """Returns the hex SHA-256 of a file, read in 1 MiB blocks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def available_cpus() -> int:
    """CPUs this process may run on (the affinity mask where the OS has one)."""
    affinity = getattr(os, "sched_getaffinity", None)
    if affinity is not None:
        return max(1, len(affinity(0)))
    return max(1, os.cpu_count() or 1)


def torch_threads_for(cpus: int, concurrent: int, override: Optional[str]) -> int:
    """Intra-op threads per request so that concurrent requests share the CPUs.

    Torch defaults to one thread per core in every call, so N concurrent RPCs
    would run N times as many threads as there are cores. An explicit override
    (SSCD_THREADS_ENV) wins and must be a positive integer.
    """
    if override is not None and override.strip():
        threads = int(override)
        if threads < 1:
            raise ValueError(f"{SSCD_THREADS_ENV} must be >= 1, got {threads}")
        return threads
    return max(1, cpus // max(1, concurrent))


def configure_threads(concurrent: int) -> int:
    """Sets torch's intra-op thread count for `concurrent` parallel requests."""
    threads = torch_threads_for(
        available_cpus(), concurrent, os.environ.get(SSCD_THREADS_ENV)
    )
    torch.set_num_threads(threads)
    return threads


def current_threads() -> int:
    """Returns torch's current intra-op thread count."""
    return int(torch.get_num_threads())


_EMBEDDER: Final[SscdEmbedder] = SscdEmbedder()


def get_embedder() -> SscdEmbedder:
    """Returns the process-wide SSCD embedder singleton."""
    return _EMBEDDER
