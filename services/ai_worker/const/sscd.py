"""SSCD embedder and descriptor-dimension constants."""

from typing import Final, Tuple

SSCD_REPO_ID: Final[str] = "m3/sscd-copy-detection"
SSCD_MODEL_FILENAME: Final[str] = "sscd_disc_mixup.torchscript.pt"
# Hub commit and file digest of the weights used for every result in the thesis.
SSCD_REVISION: Final[str] = "a76722d361b7d138325118de82afa026a3985e4f"
SSCD_WEIGHTS_SHA256: Final[str] = (
    "9f26bd4c848cc19b73d2ae92eea6e04886f61a7b764ceb7a13aeee62e6a6db56"
)
# Overrides the torch intra-op thread count of the gRPC server.
SSCD_THREADS_ENV: Final[str] = "AI_WORKER_TORCH_THREADS"
SSCD_INPUT_SHORTEST_SIDE: Final[int] = 288
SSCD_NORMALIZE_MEAN: Final[Tuple[float, float, float]] = (0.485, 0.456, 0.406)
SSCD_NORMALIZE_STD: Final[Tuple[float, float, float]] = (0.229, 0.224, 0.225)
EMBEDDING_DIMENSIONS: Final[int] = 512
EMBEDDING_EPSILON: Final[float] = 1e-12
