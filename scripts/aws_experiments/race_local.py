#!/usr/bin/env python3
"""Local measurement of the check-then-insert race in the dedup decision (T8).

Two parallel decisions for a pair of close duplicates (a DISC2021 query and
its reference) can both see an empty neighbourhood and both insert. The AI
worker prevents this with ``pg_advisory_xact_lock`` and ``SELECT ... FOR
UPDATE`` inside one transaction (``services/ai_worker/db.py``). This script
runs the same decision twice, each variant on a clean table:

* ``locked``: ``EmbeddingRepository.resolve`` on ``image_embeddings``,
* ``unlocked``: the same ``db.decide`` on a scratch table
  ``race_control_embeddings`` through a ``DecisionOps`` whose ``lock`` does
  nothing and whose ``lock_quality`` reads without ``FOR UPDATE``. The control
  code lives only here, never under ``services/``.

Pairs are processed one after another; the two members of a pair run in two
threads released together by ``threading.Barrier(2)``. A pair violates the
invariant when both calls return ``inserted``.

The measurement is local (Docker Compose pgvector), not AWS.

Usage (from services/ai_worker, the compose postgres must be running)::

    uv run --with-requirements ../../scripts/requirements-tune.txt \\
        python ../../scripts/aws_experiments/race_local.py --pairs 200 --seed 7
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import platform
import subprocess
import sys
import threading
import time
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import evalkit as ek  # noqa: E402

DATASETS_ENV = "DATASETS_DIR"
DEFAULT_DSN = "postgresql://dedup:dedup@localhost:55432/dedup"
DEFAULT_THRESHOLD = 0.60
CONTROL_TABLE = "race_control_embeddings"
MAIN_TABLE = "image_embeddings"
VARIANTS = ("locked", "unlocked")

INSERTED = "inserted"
REJECTED = "duplicate_rejected"
REPLACED = "replaced"

CAT_VIOLATION = "violation"
CAT_REJECTED = "inserted+duplicate_rejected"
CAT_REPLACED = "inserted+replaced"
CAT_OTHER = "other"
CATEGORIES = (CAT_VIOLATION, CAT_REJECTED, CAT_REPLACED, CAT_OTHER)


# ---------------------------------------------------------------------------
# Pure logic (unit-tested without a database)
# ---------------------------------------------------------------------------
def default_datasets(env: Optional[dict[str, str]] = None) -> Path:
    """Returns ``$DATASETS_DIR`` if set, else ``<repo root>/.datasets``."""
    value = (os.environ if env is None else env).get(DATASETS_ENV, "")
    return Path(value) if value else ROOT / ".datasets"


@dataclass(frozen=True)
class Pair:
    """A query and its reference with the embeddings and quality of both."""

    pair_id: str
    query_key: str
    ref_key: str
    query_vector: tuple[float, ...]
    ref_vector: tuple[float, ...]
    query_quality: float
    ref_quality: float
    distance: float


def cosine_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine distance (the pgvector ``<=>`` value) between two vectors."""
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return 1.0 - dot / norm


def filter_by_distance(
    pairs: Sequence[Pair], threshold: float
) -> tuple[list[Pair], int]:
    """Keeps pairs with distance <= threshold; returns them and the rejected count."""
    kept = [p for p in pairs if p.distance <= threshold]
    return kept, len(pairs) - len(kept)


def pair_ids_from_items(
    items: Sequence[ek.ManifestItem],
) -> list[tuple[str, ek.ManifestItem, ek.ManifestItem]]:
    """Joins every ``augmented`` item with its ``ref`` item (same group).

    The id of a pair is the query stem, which is unique per query.
    """
    refs = {i.group: i for i in items if i.cohort == "ref"}
    out = []
    for item in items:
        if item.cohort == "augmented":
            out.append((ek.stem(item.file_name), item, refs[item.group]))
    return sorted(out, key=lambda t: t[0])


def classify(statuses: Sequence[str]) -> str:
    """Maps the two statuses of a pair to a category."""
    if len(statuses) != 2:
        return CAT_OTHER
    got = sorted(statuses)
    if got == [INSERTED, INSERTED]:
        return CAT_VIOLATION
    if got == sorted([INSERTED, REJECTED]):
        return CAT_REJECTED
    if got == sorted([INSERTED, REPLACED]):
        return CAT_REPLACED
    return CAT_OTHER


def percentile(values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile (q in 0..100) of a non-empty sequence."""
    if not values:
        return float("nan")
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100.0
    lo, hi = math.floor(pos), math.ceil(pos)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def summarize_variant(
    categories: Sequence[str], timings_ms: Sequence[float], rows_in_table: int
) -> dict[str, Any]:
    """Counts of pair categories, table size and resolve latency of one variant."""
    counts = Counter(categories)
    pairs = len(categories)
    return {
        "pairs": pairs,
        "violations": counts[CAT_VIOLATION],
        "inserted_plus_duplicate_rejected": counts[CAT_REJECTED],
        "inserted_plus_replaced": counts[CAT_REPLACED],
        "other": counts[CAT_OTHER],
        "rows_in_table": rows_in_table,
        "rows_expected_without_race": pairs,
        "resolve_ms_median": percentile(timings_ms, 50),
        "resolve_ms_p95": percentile(timings_ms, 95),
        "resolve_calls": len(timings_ms),
    }


# ---------------------------------------------------------------------------
# Control variant: the same decision without serialisation
# ---------------------------------------------------------------------------
def control_sql(sql: str) -> str:
    """Redirects a worker statement to the scratch table and drops row locking."""
    quoted = f'"{MAIN_TABLE}"'
    if quoted not in sql:
        raise RuntimeError(f"statement does not reference {quoted}: {sql}")
    return sql.replace(quoted, f'"{CONTROL_TABLE}"').replace(" FOR UPDATE", "")


def make_control_ops(cur: Any) -> Any:
    """Builds the ``DecisionOps`` of the control: no advisory lock, no FOR UPDATE."""
    from db import Neighbor
    from sql import (
        ClosestStoredEmbeddingQuery,
        LockQualityScoreQuery,
        PromoteEmbeddingQuery,
        UpsertEmbeddingQuery,
    )

    nearest_sql = control_sql(ClosestStoredEmbeddingQuery().sql)
    quality_sql = control_sql(LockQualityScoreQuery().sql)
    upsert_sql = control_sql(UpsertEmbeddingQuery().sql)
    promote_sql = control_sql(PromoteEmbeddingQuery().sql)

    class UnlockedOps:
        def lock(self) -> None:
            return None

        def nearest(self, vector: str) -> Optional[Any]:
            cur.execute(nearest_sql, {"vector": vector})
            row = cur.fetchone()
            if row is None:
                return None
            return Neighbor(int(row[0]), str(row[1]), float(row[2]), float(row[3]))

        def lock_quality(self, row_id: int) -> float:
            cur.execute(quality_sql, (row_id,))
            row = cur.fetchone()
            if row is None:
                raise RuntimeError(f"row {row_id} vanished")
            return float(row[0])

        def insert(self, image_key: str, vector: str, quality_score: float) -> None:
            cur.execute(upsert_sql, (image_key, vector, quality_score))

        def replace(
            self, row_id: int, image_key: str, vector: str, quality_score: float
        ) -> None:
            cur.execute(promote_sql, (image_key, vector, quality_score, row_id))

    return UnlockedOps()


def resolve_unlocked(
    dsn: str, key: str, vector: Sequence[float], quality: float, threshold: float
) -> str:
    """Runs ``db.decide`` on the control table in its own transaction."""
    import psycopg
    from db import decide, to_vector_literal

    literal = to_vector_literal(vector)
    with psycopg.connect(dsn) as conn:  # autocommit off
        with conn.cursor() as cur:
            outcome = decide(make_control_ops(cur), key, literal, quality, threshold)
        conn.commit()
    return outcome.status


# ---------------------------------------------------------------------------
# Embedding the pairs
# ---------------------------------------------------------------------------
def load_pairs(
    datasets: Path, n_pairs: int, seed: int, cache: Path
) -> tuple[list[Pair], dict[str, Any]]:
    """Draws the DISC2021 pairs (evalkit, seed) and embeds them (cached)."""
    import evalrun as er
    import numpy as np

    paths = er.Paths(datasets.parent)
    paths.meta = datasets / "meta"
    config = ek.SampleConfig(
        n_pos=n_pairs, n_ref_extra=0, n_distract=0, dup_fraction=0.0, seed=seed
    )
    sample = er.build_manifest(paths, config)
    triples = pair_ids_from_items(sample.items)
    ids = [t[0] for t in triples]
    info = {
        "sample_counts": sample.counts(),
        "candidate_queries": sample.candidate_queries,
    }

    if cache.is_file():
        with np.load(cache, allow_pickle=False) as data:
            if list(data["ids"]) == ids:
                vectors, quality = data["vectors"], data["quality"]
                info["embeddings"] = "cache"
                return _assemble(ids, vectors, quality), info

    from embeddings.sscd import get_embedder
    from quality.score import get_scorer

    embedder = get_embedder()
    embedder.load()
    scorer = get_scorer()
    vectors_list, quality_list = [], []
    archives = {s: zipfile.ZipFile(paths.archive(s)) for s in ("refs", "queries")}
    try:
        for index, (pid, q_item, r_item) in enumerate(triples):
            for item in (q_item, r_item):
                data_bytes = archives[item.source].read(item.member)
                vectors_list.append(embedder.embed(io.BytesIO(data_bytes)))
                quality_list.append(scorer.score(io.BytesIO(data_bytes)).total)
            if (index + 1) % 20 == 0:
                print(f"embedded {index + 1}/{len(triples)} pairs", flush=True)
    finally:
        for archive in archives.values():
            archive.close()
    vectors = np.asarray(vectors_list, dtype=np.float64).reshape(len(ids), 2, -1)
    quality = np.asarray(quality_list, dtype=np.float64).reshape(len(ids), 2)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez(cache, ids=np.asarray(ids), vectors=vectors, quality=quality)
    info["embeddings"] = "computed"
    return _assemble(ids, vectors, quality), info


def _assemble(ids: Sequence[str], vectors: Any, quality: Any) -> list[Pair]:
    pairs = []
    for i, pid in enumerate(ids):
        q_vec = tuple(float(x) for x in vectors[i][0])
        r_vec = tuple(float(x) for x in vectors[i][1])
        pairs.append(
            Pair(
                pair_id=pid,
                query_key=f"q_{pid}",
                ref_key=f"r_{pid}",
                query_vector=q_vec,
                ref_vector=r_vec,
                query_quality=float(quality[i][0]),
                ref_quality=float(quality[i][1]),
                distance=cosine_distance(q_vec, r_vec),
            )
        )
    return pairs


# ---------------------------------------------------------------------------
# Running one variant
# ---------------------------------------------------------------------------
Call = Callable[[], str]


def race(call_a: Call, call_b: Call) -> list[tuple[str, float]]:
    """Runs both calls in threads released together; returns (status, ms) each."""
    barrier = threading.Barrier(2)
    results: list[Optional[tuple[str, float]]] = [None, None]
    errors: list[BaseException] = []

    def worker(slot: int, fn: Call) -> None:
        try:
            barrier.wait()
            started = time.perf_counter()
            status = fn()
            results[slot] = (status, (time.perf_counter() - started) * 1000)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            errors.append(exc)

    threads = [
        threading.Thread(target=worker, args=(0, call_a)),
        threading.Thread(target=worker, args=(1, call_b)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return [r for r in results if r is not None]


def run_variant(
    variant: str, pairs: Sequence[Pair], dsn: str, threshold: float
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Clears the variant's table, runs all pairs one by one and summarises."""
    import psycopg
    from db import EmbeddingRepository, to_vector_literal  # noqa: F401

    table = MAIN_TABLE if variant == "locked" else CONTROL_TABLE
    with psycopg.connect(dsn, autocommit=True) as conn:
        if variant == "locked":
            conn.execute(f"TRUNCATE {MAIN_TABLE} RESTART IDENTITY")
        else:
            conn.execute(f"DROP TABLE IF EXISTS {CONTROL_TABLE}")
            conn.execute(
                f"CREATE TABLE {CONTROL_TABLE} (LIKE {MAIN_TABLE} INCLUDING ALL)"
            )
    repo = EmbeddingRepository(dsn)

    def caller(key: str, vec: Sequence[float], quality: float) -> Call:
        if variant == "locked":
            return lambda: repo.resolve(key, vec, quality, threshold).status
        return lambda: resolve_unlocked(dsn, key, vec, quality, threshold)

    rows: list[dict[str, Any]] = []
    categories: list[str] = []
    timings: list[float] = []
    for pair in pairs:
        (status_q, ms_q), (status_r, ms_r) = race(
            caller(pair.query_key, pair.query_vector, pair.query_quality),
            caller(pair.ref_key, pair.ref_vector, pair.ref_quality),
        )
        category = classify([status_q, status_r])
        categories.append(category)
        timings.extend([ms_q, ms_r])
        rows.append(
            {
                "variant": variant,
                "pair_id": pair.pair_id,
                "distance": f"{pair.distance:.6f}",
                "query_quality": f"{pair.query_quality:.6f}",
                "ref_quality": f"{pair.ref_quality:.6f}",
                "query_status": status_q,
                "ref_status": status_r,
                "category": category,
                "query_ms": f"{ms_q:.3f}",
                "ref_ms": f"{ms_r:.3f}",
            }
        )
    with psycopg.connect(dsn, autocommit=True) as conn:
        count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        if variant == "unlocked":
            conn.execute(f"DROP TABLE IF EXISTS {CONTROL_TABLE}")
        else:
            conn.execute(f"TRUNCATE {MAIN_TABLE} RESTART IDENTITY")
    return rows, summarize_variant(categories, timings, int(count))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def git_value(*args: str) -> str:
    """Output of a git command in the repository root ('' on failure)."""
    try:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--pairs", type=int, default=200)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--dsn", default=DEFAULT_DSN)
    parser.add_argument("--datasets", type=Path, default=default_datasets())
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "poc")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    sys.path.insert(0, str(ROOT / "services" / "ai_worker"))
    import psycopg
    import torch
    from db import EmbeddingRepository

    started_at = datetime.now()
    cache = (
        args.datasets
        / "meta"
        / ".eval_work"
        / f"race_pairs_n{args.pairs}_s{args.seed}.npz"
    )
    all_pairs, info = load_pairs(args.datasets, args.pairs, args.seed, cache)
    pairs, rejected = filter_by_distance(all_pairs, args.threshold)
    print(
        f"pairs: drawn {len(all_pairs)}, kept {len(pairs)}, over threshold {rejected}"
    )

    EmbeddingRepository(args.dsn).init_schema()
    with psycopg.connect(args.dsn) as conn:
        pgvector = conn.execute(
            "SELECT extversion FROM pg_extension WHERE extname='vector'"
        ).fetchone()[0]

    all_rows: list[dict[str, Any]] = []
    variants: dict[str, Any] = {}
    for variant in VARIANTS:
        rows, summary = run_variant(variant, pairs, args.dsn, args.threshold)
        all_rows.extend(rows)
        variants[variant] = summary
        print(variant, json.dumps(summary))

    out_dir = args.out / f"race_{started_at:%Y-%m-%d_%H-%M-%S}"
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "pairs.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    summary = {
        "date": started_at.isoformat(timespec="seconds"),
        "commit": git_value("rev-parse", "HEAD"),
        "code_dirty": bool(
            git_value("status", "--porcelain", "--", "scripts", "services")
        ),
        "parameters": {
            "pairs_requested": args.pairs,
            "seed": args.seed,
            "threshold": args.threshold,
            "pairs_drawn": len(all_pairs),
            "pairs_over_threshold_rejected": rejected,
            "pairs_used": len(pairs),
            "pgvector": pgvector,
            "torch": torch.__version__,
            "torch_threads": torch.get_num_threads(),
            "python": platform.python_version(),
            "platform": platform.platform(),
            "pg_lock_id": 74821001,
            "isolation": "READ COMMITTED (server default)",
            "embeddings": info["embeddings"],
            "sample": info["sample_counts"],
        },
        "variants": variants,
    }
    (out_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
