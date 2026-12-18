"""Stack parameters read from CDK context (``-c key=value`` or cdk.json).

Every tunable value of the stack lives here, with its default. Required values
(budget e-mail and limit) have no default: synthesis stops with a clear error
when they are missing, so no address or amount is ever hard-coded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

DEPLOY_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = DEPLOY_DIR.parent

PROJECT_TAG_KEY = "project"
PROJECT_TAG_VALUE = "s3-dedup-thesis"
REGION = "eu-central-1"

# Fixed design values (rulings of the PoC design, not tunables).
GATEWAY_TIMEOUT_S = 60
GATEWAY_MEMORY_MB = 512
AI_WORKER_TIMEOUT_S = 180
AI_WORKER_TORCH_THREADS = 2
# Lambda SQS guidance: visibility timeout >= 6 x function timeout.
VISIBILITY_FACTOR = 6
MAX_RECEIVE_COUNT = 5
SOURCE_RETENTION_DAYS = 4
DLQ_RETENTION_DAYS = 14
# Longer than the DLQ retention, so an object outlives every message about it.
INCOMING_EXPIRATION_DAYS = 15
LOG_RETENTION_DAYS = 14
AURORA_AUTO_PAUSE_S = 300
IDEMPOTENCY_LEASE_S = 300
INCOMING_BATCH_SIZE = 10
RESULTS_BATCH_SIZE = 10
SEMANTIC_BATCH_SIZE = 1
DB_NAME = "dedup"
DB_ADMIN_USER = "dedup_admin"
INCOMING_PREFIX = "incoming/"
PAYLOADS_PREFIX = "payloads/"
METADATA_PREFIX = "metadata/"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ContextSource(Protocol):
    def try_get_context(self, key: str) -> Any: ...


class ConfigError(ValueError):
    """A context value is missing or invalid; synthesis cannot continue."""


@dataclass(frozen=True)
class StackParams:
    budget_email: str
    budget_limit_usd: float
    aurora_max_acu: float = 2
    ai_worker_memory_mb: int = 3008
    incoming_max_concurrency: int = 10
    results_max_concurrency: int = 10
    semantic_max_concurrency: int = 2
    dedup_threshold: str = "0.60"
    snap_start: bool = False
    gateway_asset_path: str = "build/gateway-fn"

    @classmethod
    def from_context(cls, node: ContextSource) -> StackParams:
        email = node.try_get_context("budgetEmail")
        limit = node.try_get_context("budgetLimitUsd")
        missing = [
            name
            for name, value in (("budgetEmail", email), ("budgetLimitUsd", limit))
            if value is None or str(value).strip() == ""
        ]
        if missing:
            raise ConfigError(
                "missing required CDK context: "
                + ", ".join(missing)
                + " (pass e.g. -c budgetEmail=you@example.com -c budgetLimitUsd=10)"
            )
        email = str(email).strip()
        if not _EMAIL_RE.match(email):
            raise ConfigError(f"budgetEmail is not an e-mail address: {email!r}")
        params = cls(
            budget_email=email,
            budget_limit_usd=_positive_float(node, "budgetLimitUsd", None),
            aurora_max_acu=_positive_float(node, "auroraMaxAcu", cls.aurora_max_acu),
            ai_worker_memory_mb=_int_in(
                node, "aiWorkerMemoryMb", cls.ai_worker_memory_mb, 128, 10240
            ),
            incoming_max_concurrency=_int_in(
                node, "incomingMaxConcurrency", cls.incoming_max_concurrency, 2
            ),
            results_max_concurrency=_int_in(
                node, "resultsMaxConcurrency", cls.results_max_concurrency, 2
            ),
            semantic_max_concurrency=_int_in(
                node, "semanticMaxConcurrency", cls.semantic_max_concurrency, 2
            ),
            dedup_threshold=_threshold(node, cls.dedup_threshold),
            snap_start=_bool(node, "snapStart", cls.snap_start),
            gateway_asset_path=str(
                node.try_get_context("gatewayAssetPath") or cls.gateway_asset_path
            ),
        )
        if not 1 <= params.aurora_max_acu <= 256:
            raise ConfigError("auroraMaxAcu must be between 1 and 256")
        return params

    @property
    def gateway_asset_dir(self) -> Path:
        path = Path(self.gateway_asset_path)
        return path if path.is_absolute() else DEPLOY_DIR / path


def _raw(node: ContextSource, key: str) -> Any:
    value = node.try_get_context(key)
    return None if value is None or str(value).strip() == "" else value


def _positive_float(node: ContextSource, key: str, default: float | None) -> float:
    value = _raw(node, key)
    if value is None:
        if default is None:
            raise ConfigError(f"missing required CDK context: {key}")
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{key} must be a number, got {value!r}") from exc
    if not number > 0:
        raise ConfigError(f"{key} must be positive, got {value!r}")
    return number


def _int_in(
    node: ContextSource, key: str, default: int, low: int, high: int = 1000
) -> int:
    value = _raw(node, key)
    if value is None:
        return default
    try:
        number = int(str(value))
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {value!r}") from exc
    if not low <= number <= high:
        raise ConfigError(f"{key} must be in [{low}, {high}], got {number}")
    return number


def _bool(node: ContextSource, key: str, default: bool) -> bool:
    value = _raw(node, key)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    raise ConfigError(f"{key} must be true or false, got {value!r}")


def _threshold(node: ContextSource, default: str) -> str:
    value = _raw(node, "dedupThreshold")
    if value is None:
        return default
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"dedupThreshold must be a number, got {value!r}") from exc
    # gateway-fn accepts a maximum cosine distance in (0, 2].
    if not 0 < number <= 2:
        raise ConfigError(f"dedupThreshold must be in (0, 2], got {value!r}")
    return str(value)
