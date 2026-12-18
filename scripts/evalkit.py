"""Testable evaluation logic for ``eval_meta.ipynb`` and ``tune_threshold.ipynb``.

The module holds everything that decides *what* is measured, so that it can be
unit-tested without the gateway, Docker or the SSCD model:

* sampling of the DISC2021 evaluation set (E1, E2),
* labelling of gateway events through equivalence groups (E3, E4),
* aggregation of per-batch gateway snapshots (E5),
* reading only the new lines of the AI worker event log (E8),
* system-level and pair-level rates with Wilson intervals (E9, T3),
* nearest-neighbour error rates, group-bootstrap intervals and threshold
  cross-validation over groups (X1, X2).

Nothing here talks to S3, DynamoDB, PostgreSQL or gRPC; the runner lives in
``evalrun.py`` and the figures in ``evalplots.py``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png"})
DUP_SUFFIX = "_dup"

COHORTS = ("ref", "exact_dup", "augmented", "distractor")
OUTCOMES = ("inserted", "hash_duplicate", "semantic_duplicate", "replaced", "failed")
LABELS = (
    "TP_dedup",
    "TP_substitute",
    "FP_dedup",
    "FP_substitute",
    "FN",
    "TN",
    "failed",
)
STAGES = ("chunk", "full_hash", "similarity", "upload", "retire")
AI_TIMINGS = ("score_ms", "embed_ms", "resolve_ms")

# Snapshot keys that are additive across gateway invocations.
SUM_KEYS = (
    "total_processed_count",
    "total_processed_bytes",
    "uploaded_unique_count",
    "uploaded_unique_bytes",
    "full_hash_duplicate_count",
    "full_hash_saved_bytes",
    "semantic_duplicate_count",
    "semantic_saved_bytes",
    "replaced_count",
    "replaced_deleted_bytes",
    "failed_count",
    "failed_bytes",
    "bytes_not_uploaded",
    "bytes_removed_from_bucket",
    "total_storage_saved_bytes",
    "elapsed_seconds",
)
DERIVED_KEYS = (
    "bytes_not_uploaded_percent",
    "ai_bypass_rate_percent",
    "images_per_second",
    "megabytes_per_second",
    "estimated_monthly_savings_usd",
)
QUERY_ID = re.compile(r"^Q\d+$")
BYTES_PER_GIB = 1024**3
S3_STANDARD_USD_PER_GB_MONTH = 0.023  # same constant as the gateway


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def stem(name: str) -> str:
    """Returns the base name without extension (works for ZIP member paths)."""
    return Path(name.replace("\\", "/")).stem


def group_key(file_name: str) -> str:
    """Returns the equivalence-group key: the stem without the ``_dup`` suffix."""
    base = stem(file_name)
    return base[: -len(DUP_SUFFIX)] if base.endswith(DUP_SUFFIX) else base


def dup_name(file_name: str) -> str:
    """Returns the file name of the exact copy of a reference (``R_dup.jpg``)."""
    path = Path(file_name)
    return f"{path.stem}{DUP_SUFFIX}{path.suffix}"


def sha256_bytes(data: bytes) -> str:
    """Returns the hex SHA-256 of a byte string."""
    return hashlib.sha256(data).hexdigest()


def sha256_path(path: Path) -> str:
    """Returns the hex SHA-256 of a file read in 1 MiB blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_jsonl(path: Path, start_line: int = 0) -> list[dict]:
    """Loads JSON objects from a JSONL file, skipping the first ``start_line``.

    A trailing line without a newline is ignored, because the writer may still
    be appending it.
    """
    if not path.is_file():
        return []
    rows: list[dict] = []
    with path.open("r", encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            if index < start_line or not line.endswith("\n"):
                continue
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def count_lines(path: Path) -> int:
    """Counts complete (newline-terminated) lines of a text file."""
    if not path.is_file():
        return 0
    with path.open("rb") as handle:
        return sum(1 for line in handle if line.endswith(b"\n"))


# ---------------------------------------------------------------------------
# E1, E2 - sample selection
# ---------------------------------------------------------------------------
def load_ground_truth(path: Path) -> dict[str, str]:
    """Maps query stem to reference stem.

    The DISC2021 file has lines ``<query_id>,<reference_id>``. A header line
    (any first field that is not a query id) is skipped explicitly; rows with an
    empty reference are queries without a match and are not returned.
    """
    mapping: dict[str, str] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row_index, row in enumerate(csv.reader(handle)):
            if not row or not row[0].strip():
                continue
            query = row[0].strip()
            if row_index == 0 and not QUERY_ID.match(query):
                continue  # header, e.g. "query_id,reference_id"
            ref = row[1].strip() if len(row) > 1 else ""
            if ref:
                mapping[query] = ref
    return mapping


def ground_truth_range(truth: Mapping[str, str]) -> tuple[str, str]:
    """Returns the smallest and largest query id covered by the answer file."""
    if not truth:
        raise ValueError("empty ground truth")
    return min(truth), max(truth)


@dataclass(frozen=True)
class SampleConfig:
    """Sampling parameters of one evaluation run (first notebook cell)."""

    n_pos: int = 200
    n_ref_extra: int = 800
    n_distract: int = 200
    dup_fraction: float = 0.20
    seed: int = 7


@dataclass(frozen=True)
class ManifestItem:
    """One file of the evaluation set."""

    file_name: str
    cohort: str
    group: str
    source: str  # "refs" or "queries" - which archive holds the member
    member: str  # member name inside the archive
    phase: str  # mode A phase: "refs", "dups" or "queries"
    sha256: str = ""
    size_bytes: int = 0


@dataclass
class Sample:
    """The evaluation set together with the facts needed to describe it."""

    items: list[ManifestItem]
    config: SampleConfig
    truth_range: tuple[str, str]
    candidate_queries: int
    distractor_pool: int
    background_pool: int

    def counts(self) -> dict[str, int]:
        """Returns the number of files per cohort."""
        counter = Counter(item.cohort for item in self.items)
        return {cohort: counter.get(cohort, 0) for cohort in COHORTS}

    def by_file(self) -> dict[str, ManifestItem]:
        """Indexes the manifest by file name."""
        return {item.file_name: item for item in self.items}


def _members_by_stem(members: Iterable[str]) -> dict[str, str]:
    """Maps image stem to the archive member name (images only)."""
    out: dict[str, str] = {}
    for member in members:
        if member.endswith("/"):
            continue
        if Path(member).suffix.lower() not in IMAGE_EXTS:
            continue
        out.setdefault(stem(member), member)
    return out


def build_sample(
    ref_members: Iterable[str],
    query_members: Iterable[str],
    truth: Mapping[str, str],
    config: SampleConfig,
) -> Sample:
    """Draws the evaluation set so that every augmented query has its original.

    Steps (E1, E2):

    1. keep only queries whose reference is a member of the available archive,
    2. draw ``n_pos`` of them (cohort ``augmented``) and add their references,
    3. add ``n_ref_extra`` references that no query in the answer file points to
       (index background),
    4. add exact copies ``R_dup`` for ``round(dup_fraction * refs)`` references,
    5. add ``n_distract`` queries absent from the answer file but inside the
       query-id range it covers (cohort ``distractor``).

    All pools are sorted before drawing, so the result depends only on the seed.
    """
    refs = _members_by_stem(ref_members)
    queries = _members_by_stem(query_members)
    if not truth:
        raise ValueError("ground truth is empty")
    low, high = ground_truth_range(truth)
    rng = random.Random(config.seed)

    candidates = sorted(q for q in queries if q in truth and truth[q] in refs)
    if len(candidates) < config.n_pos:
        raise ValueError(
            f"only {len(candidates)} queries have their reference in the archive; "
            f"N_POS={config.n_pos} is too large"
        )
    positives = sorted(rng.sample(candidates, config.n_pos))
    pos_refs = sorted({truth[q] for q in positives})

    answered_refs = set(truth.values())
    background = sorted(r for r in refs if r not in answered_refs)
    if len(background) < config.n_ref_extra:
        raise ValueError("not enough background references for N_REF_EXTRA")
    extra_refs = sorted(rng.sample(background, config.n_ref_extra))

    distractor_pool = sorted(q for q in queries if q not in truth and low <= q <= high)
    if len(distractor_pool) < config.n_distract:
        raise ValueError("not enough distractor queries for N_DISTRACT")
    distractors = sorted(rng.sample(distractor_pool, config.n_distract))

    all_refs = sorted(set(pos_refs) | set(extra_refs))
    n_dups = int(round(len(all_refs) * config.dup_fraction))
    dup_refs = sorted(rng.sample(all_refs, n_dups)) if n_dups else []

    items: list[ManifestItem] = []
    for ref in all_refs:
        member = refs[ref]
        items.append(
            ManifestItem(Path(member).name, "ref", ref, "refs", member, "refs")
        )
    for ref in dup_refs:
        member = refs[ref]
        items.append(
            ManifestItem(
                dup_name(Path(member).name), "exact_dup", ref, "refs", member, "dups"
            )
        )
    for query in positives:
        member = queries[query]
        items.append(
            ManifestItem(
                Path(member).name,
                "augmented",
                truth[query],
                "queries",
                member,
                "queries",
            )
        )
    for query in distractors:
        member = queries[query]
        items.append(
            ManifestItem(
                Path(member).name, "distractor", query, "queries", member, "queries"
            )
        )
    sample = Sample(
        items=items,
        config=config,
        truth_range=(low, high),
        candidate_queries=len(candidates),
        distractor_pool=len(distractor_pool),
        background_pool=len(background),
    )
    check_sample(sample)
    return sample


def check_sample(sample: Sample) -> None:
    """Asserts the invariants of E1: unique names, originals present."""
    names = [item.file_name for item in sample.items]
    if len(names) != len(set(names)):
        raise AssertionError("duplicate file names in the manifest")
    ref_groups = {item.group for item in sample.items if item.cohort == "ref"}
    missing = [
        item.file_name
        for item in sample.items
        if item.cohort in ("augmented", "exact_dup") and item.group not in ref_groups
    ]
    if missing:
        raise AssertionError(
            f"originals missing for {len(missing)} files: {missing[:5]}"
        )
    distractor_groups = {
        item.group for item in sample.items if item.cohort == "distractor"
    }
    if distractor_groups & ref_groups:
        raise AssertionError("a distractor shares a group with a reference")


def phase_order(
    items: Sequence[ManifestItem], seed: int, mode: str
) -> list[tuple[str, list[ManifestItem]]]:
    """Returns the processing phases for mode ``A`` or ``B`` (E6).

    Mode A: references, then exact copies, then queries (augmented and
    distractor mixed). Mode B: the whole sample mixed in one phase.
    """
    rng = random.Random(seed)
    if mode == "B":
        mixed = list(items)
        rng.shuffle(mixed)
        return [("all", mixed)]
    if mode != "A":
        raise ValueError("mode must be 'A' or 'B'")
    phases = []
    for phase in ("refs", "dups", "queries"):
        part = [item for item in items if item.phase == phase]
        rng.shuffle(part)
        phases.append((phase, part))
    return phases


def batches(items: Sequence[Any], size: int) -> list[list[Any]]:
    """Splits a list into consecutive batches (``size <= 0`` means one batch)."""
    if size <= 0 or size >= len(items):
        return [list(items)] if items else []
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def write_manifest(path: Path, items: Sequence[ManifestItem]) -> None:
    """Writes ``manifest.csv`` (file, cohort, group, SHA-256, size, ...)."""
    fields = ["file_name", "cohort", "group", "sha256", "size_bytes", "phase"]
    fields += ["source", "member"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in items:
            row = asdict(item)
            writer.writerow({key: row[key] for key in fields})


def read_manifest(path: Path) -> list[ManifestItem]:
    """Reads ``manifest.csv`` back into manifest items."""
    with path.open(encoding="utf-8", newline="") as handle:
        return [
            ManifestItem(
                file_name=row["file_name"],
                cohort=row["cohort"],
                group=row["group"],
                source=row["source"],
                member=row["member"],
                phase=row["phase"],
                sha256=row["sha256"],
                size_bytes=int(row["size_bytes"] or 0),
            )
            for row in csv.DictReader(handle)
        ]


# ---------------------------------------------------------------------------
# E3, E4 - labelling through equivalence groups
# ---------------------------------------------------------------------------
@dataclass
class LabeledEvent:
    """One gateway event with its group-level verdict."""

    order: int
    file: str
    cohort: str
    group: str
    outcome: str
    label: str
    group_present: bool
    representative: str
    representative_group: str
    rep_resolved: bool
    event: dict = field(repr=False, default_factory=dict)


def label_events(
    events: Sequence[Mapping[str, Any]],
    manifest: Mapping[str, ManifestItem],
    prior_stored: Iterable[str] = (),
) -> list[LabeledEvent]:
    """Replays the store from consecutive events and labels each one (E3, E4).

    ``events`` must be in the order of ``events.jsonl`` (completion order),
    concatenated over batches and phases of one run. ``prior_stored`` lists
    files stored before the first event (empty after a clean reset).

    * ``inserted`` adds the file as a representative;
    * ``replaced`` swaps ``existing_image_key`` for the new file;
    * ``semantic_duplicate`` and ``hash_duplicate`` add nothing.

    The representative of a ``hash_duplicate`` is the object named by the
    event's ``existing_s3_key`` (K3); for events without it (older runs) it is
    the stored file with the same local SHA-256.
    """
    stored: dict[str, str] = {}  # file -> group
    ever_stored: dict[str, str] = {}
    retired: set[str] = set()

    def group_of(name: str) -> str:
        item = manifest.get(name)
        return item.group if item is not None else group_key(name)

    def sha_of(name: str) -> str:
        item = manifest.get(name)
        return item.sha256 if item is not None else ""

    for name in prior_stored:
        stored[name] = ever_stored[name] = group_of(name)

    labeled: list[LabeledEvent] = []
    for order, event in enumerate(events):
        name = str(event.get("file", ""))
        item = manifest.get(name)
        if item is None:
            continue
        outcome = str(event.get("outcome", "failed"))
        group = item.group
        present = any(g == group for f, g in stored.items() if f != name)
        rep = ""
        rep_resolved = True

        if outcome == "failed":
            label = "failed"
        elif outcome == "inserted":
            label = "FN" if present else "TN"
            if name not in retired:
                stored[name] = ever_stored[name] = group
        elif outcome == "semantic_duplicate":
            rep = str(event.get("existing_image_key") or "")
            label = "TP_dedup" if group_of(rep) == group else "FP_dedup"
        elif outcome == "replaced":
            rep = str(event.get("existing_image_key") or "")
            label = "TP_substitute" if group_of(rep) == group else "FP_substitute"
            stored.pop(rep, None)
            retired.add(rep)
            stored[name] = ever_stored[name] = group
        elif outcome == "hash_duplicate":
            kept = str(event.get("existing_s3_key") or "").rsplit("/", 1)[-1]
            digest = item.sha256
            same = [kept] if kept and kept != name and kept in manifest else []
            if not same:
                same = [
                    f for f in stored if f != name and digest and sha_of(f) == digest
                ]
            if not same:
                same = [
                    f
                    for f in ever_stored
                    if f != name and digest and sha_of(f) == digest
                ]
            if not same:
                same = [
                    f
                    for f, other in manifest.items()
                    if f != name and digest and other.sha256 == digest
                ]
                rep_resolved = False
            rep = (
                sorted(same, key=lambda f: (group_of(f) != group, f))[0] if same else ""
            )
            label = "TP_dedup" if rep and group_of(rep) == group else "FP_dedup"
        else:
            label = "failed"

        labeled.append(
            LabeledEvent(
                order=order,
                file=name,
                cohort=item.cohort,
                group=group,
                outcome=outcome,
                label=label,
                group_present=present,
                representative=rep,
                representative_group=group_of(rep) if rep else "",
                rep_resolved=rep_resolved,
                event=dict(event),
            )
        )
    return labeled


def label_matrix(labeled: Sequence[LabeledEvent]) -> dict[str, dict[str, int]]:
    """Counts labels per cohort (rows: cohorts, columns: labels)."""
    matrix = {cohort: {label: 0 for label in LABELS} for cohort in COHORTS}
    for row in labeled:
        matrix.setdefault(row.cohort, {label: 0 for label in LABELS})
        matrix[row.cohort][row.label] += 1
    return matrix


def outcome_matrix(labeled: Sequence[LabeledEvent]) -> dict[str, dict[str, int]]:
    """Counts gateway outcomes per cohort."""
    matrix = {cohort: {outcome: 0 for outcome in OUTCOMES} for cohort in COHORTS}
    for row in labeled:
        matrix.setdefault(row.cohort, {o: 0 for o in OUTCOMES})
        matrix[row.cohort][row.outcome] = matrix[row.cohort].get(row.outcome, 0) + 1
    return matrix


def semantic_distance(event: Mapping[str, Any]) -> float:
    """Returns the logged nearest-neighbour distance with the gateway semantics.

    The gateway omits the field when it equals 0, so a missing value means 0 for
    every outcome that reached the AI worker; ``hash_duplicate`` never reached
    it and gets NaN, as does a failure without the field.
    """
    outcome = event.get("outcome")
    if "semantic_distance" in event:
        return float(event["semantic_distance"])
    if outcome in ("inserted", "semantic_duplicate", "replaced"):
        return 0.0
    return math.nan


def stage_durations(event: Mapping[str, Any]) -> dict[str, float]:
    """Returns the duration of each analysed stage (NaN when it did not run)."""
    out = {f"{name}_ms": math.nan for name in STAGES}
    for stage in event.get("stages") or []:
        name = stage.get("name")
        if name in STAGES:
            out[f"{name}_ms"] = float(stage.get("duration_ms") or 0.0)
    return out


def labeled_rows(
    labeled: Sequence[LabeledEvent],
    ai_by_key: Mapping[str, Mapping[str, Any]] | None = None,
    extra: Mapping[str, Mapping[str, Any]] | None = None,
    manifest: Mapping[str, ManifestItem] | None = None,
) -> list[dict[str, Any]]:
    """Flattens labelled events into rows of ``events_labeled.csv`` (E9).

    ``extra`` maps a file name to additional columns (phase, batch, ...).
    """
    ai_by_key = ai_by_key or {}
    rows: list[dict[str, Any]] = []
    for item in labeled:
        event = item.event
        stages = stage_durations(event)
        total = sum(v for v in stages.values() if not math.isnan(v))
        ai = ai_by_key.get(item.file, {})
        info = manifest.get(item.file) if manifest else None
        row: dict[str, Any] = {
            "order": item.order,
            "file": item.file,
            "cohort": item.cohort,
            "group": item.group,
            "sha256": info.sha256 if info else "",
            "outcome": item.outcome,
            "label": item.label,
            "group_present": int(item.group_present),
            "representative": item.representative,
            "representative_group": item.representative_group,
            "rep_resolved": int(item.rep_resolved),
            "existing_image_key": event.get("existing_image_key", ""),
            "semantic_distance": semantic_distance(event),
            "quality_score": float(event.get("quality_score") or 0.0),
            "size_bytes": int(event.get("size_bytes") or 0),
            "upload_skipped": int(bool(event.get("upload_skipped"))),
            "upload_bytes": int(event.get("upload_bytes") or 0),
            "retire_bytes": int(event.get("retire_bytes") or 0),
            **stages,
            "stages_total_ms": total,
            "ai_status": ai.get("status", ""),
            "ai_distance": ai.get("distance", math.nan),
            **{key: ai.get(key, math.nan) for key in AI_TIMINGS},
            "error": event.get("error", ""),
        }
        if extra:
            row.update(extra.get(item.file, {}))
        rows.append(row)
    return rows


def write_rows(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    """Writes dictionaries to CSV with the union of their keys as header."""
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


# ---------------------------------------------------------------------------
# E5 - aggregation of gateway snapshots
# ---------------------------------------------------------------------------
def derive_metrics(sums: Mapping[str, float]) -> dict[str, float]:
    """Recomputes percentages and throughput from additive counters.

    The formulas mirror ``analytics.Collector.Snapshot`` in the gateway.
    """
    total_n = float(sums.get("total_processed_count", 0))
    total_b = float(sums.get("total_processed_bytes", 0))
    failed_n = float(sums.get("failed_count", 0))
    failed_b = float(sums.get("failed_bytes", 0))
    not_uploaded = float(sums.get("bytes_not_uploaded", 0))
    removed = float(sums.get("bytes_removed_from_bucket", 0))
    elapsed = float(sums.get("elapsed_seconds", 0))
    completed = total_n - failed_n
    successful_bytes = total_b - failed_b
    return {
        "bytes_not_uploaded_percent": (
            not_uploaded / successful_bytes * 100 if successful_bytes > 0 else 0.0
        ),
        "ai_bypass_rate_percent": (
            float(sums.get("full_hash_duplicate_count", 0)) / completed * 100
            if completed > 0
            else 0.0
        ),
        "images_per_second": total_n / elapsed if elapsed > 0 else 0.0,
        "megabytes_per_second": total_b / (1024 * 1024) / elapsed
        if elapsed > 0
        else 0.0,
        "estimated_monthly_savings_usd": (not_uploaded + removed)
        / BYTES_PER_GIB
        * S3_STANDARD_USD_PER_GB_MONTH,
    }


def aggregate_snapshots(snapshots: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """Sums counters and bytes over batches and recomputes derived metrics (E5)."""
    sums: dict[str, float] = {key: 0 for key in SUM_KEYS}
    batches_seen = 0
    for snap in snapshots:
        batches_seen += 1
        for key in SUM_KEYS:
            value = snap.get(key, 0) or 0
            sums[key] += value
    out: dict[str, float] = dict(sums)
    out.update(derive_metrics(sums))
    out["batches"] = batches_seen
    return out


# ---------------------------------------------------------------------------
# E8 - AI worker events
# ---------------------------------------------------------------------------
def ai_events_by_key(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict]:
    """Indexes AI worker events by ``image_key`` (the last one wins)."""
    out: dict[str, dict] = {}
    for row in rows:
        key = str(row.get("image_key", ""))
        if key:
            out[key] = dict(row)
    return out


# ---------------------------------------------------------------------------
# Rates and intervals (E9, T3)
# ---------------------------------------------------------------------------
def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> tuple:
    """Returns the Wilson score interval ``(low, high)`` for a proportion."""
    if n <= 0:
        return (math.nan, math.nan)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    low = 0.0 if successes == 0 else max(0.0, centre - half)
    high = 1.0 if successes == n else min(1.0, centre + half)
    return (low, high)


def rate(successes: int, n: int) -> dict[str, float]:
    """Returns a proportion with its 95% Wilson interval."""
    low, high = wilson_interval(successes, n)
    return {
        "k": successes,
        "n": n,
        "value": successes / n if n else math.nan,
        "ci_low": low,
        "ci_high": high,
    }


def system_rates(labeled: Sequence[LabeledEvent]) -> dict[str, Any]:
    """System-level TPR and FPR over files (excluding ``failed``).

    A file is *condition positive* when a representative of its group was in the
    store at processing time. TPR = matches to the own group / positives;
    FPR = negatives matched to any representative / negatives.
    """
    ok = [row for row in labeled if row.label != "failed"]
    tp = sum(1 for row in ok if row.label in ("TP_dedup", "TP_substitute"))
    positives = [row for row in ok if row.group_present]
    negatives = [row for row in ok if not row.group_present]
    fp_neg = sum(1 for row in negatives if row.label in ("FP_dedup", "FP_substitute"))
    fp_all = sum(1 for row in ok if row.label in ("FP_dedup", "FP_substitute"))
    fp_pos = fp_all - fp_neg
    out: dict[str, Any] = {
        "tpr": rate(tp, len(positives)),
        "fpr": rate(fp_neg, len(negatives)),
        "precision": rate(tp, tp + fp_all),
        "counts": {
            "positives": len(positives),
            "negatives": len(negatives),
            "tp": tp,
            "fn": sum(1 for row in ok if row.label == "FN"),
            "tn": sum(1 for row in ok if row.label == "TN"),
            "fp_on_negatives": fp_neg,
            "fp_on_positives": fp_pos,
            "failed": len(labeled) - len(ok),
        },
    }
    per_cohort: dict[str, Any] = {}
    for cohort in COHORTS:
        rows = [row for row in ok if row.cohort == cohort]
        pos = [row for row in rows if row.group_present]
        neg = [row for row in rows if not row.group_present]
        per_cohort[cohort] = {
            "files": len(rows),
            "tpr": rate(
                sum(1 for r in pos if r.label in ("TP_dedup", "TP_substitute")),
                len(pos),
            ),
            "fpr": rate(
                sum(1 for r in neg if r.label in ("FP_dedup", "FP_substitute")),
                len(neg),
            ),
        }
    out["per_cohort"] = per_cohort
    return out


def finops_inputs(rows: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Derives the X, Y, Z shares, mean file size and Z size ratio (F2, F4)."""
    done = [row for row in rows if row.get("outcome") != "failed"]
    n = len(done)
    if n == 0:
        return {}
    count = Counter(row.get("outcome") for row in done)
    sizes = [int(row.get("size_bytes") or 0) for row in done]
    replaced = [row for row in done if row.get("outcome") == "replaced"]
    new_bytes = sum(int(row.get("size_bytes") or 0) for row in replaced)
    old_bytes = sum(int(row.get("retire_bytes") or 0) for row in replaced)
    return {
        "files": n,
        "x_semantic": count["semantic_duplicate"] / n,
        "y_full": count["hash_duplicate"] / n,
        "z_substituted": count["replaced"] / n,
        "avg_file_mb": sum(sizes) / n / (1024 * 1024),
        "z_size_ratio": new_bytes / old_bytes if old_bytes > 0 else 1.0,
        "replaced_files": len(replaced),
    }


# ---------------------------------------------------------------------------
# T2, T3 - pair-level threshold analysis
# ---------------------------------------------------------------------------
def tpr_fpr_at(
    pos: Sequence[float], neg: Sequence[float], threshold: float
) -> dict[str, Any]:
    """TPR and FPR of the rule ``d_cos <= threshold`` with Wilson intervals."""
    tp = sum(1 for d in pos if d <= threshold)
    fp = sum(1 for d in neg if d <= threshold)
    return {
        "threshold": threshold,
        "tpr": rate(tp, len(pos)),
        "fpr": rate(fp, len(neg)),
    }


def roc_auc(pos: Sequence[float], neg: Sequence[float]) -> float:
    """AUC for a score where *smaller* distance means *positive*.

    Equals P(d_pos < d_neg) + 0.5 * P(d_pos == d_neg) (Mann-Whitney statistic).
    """
    if not pos or not neg:
        return math.nan
    tagged = sorted([(d, 1) for d in pos] + [(d, 0) for d in neg])
    wins = 0.0
    neg_greater = len(neg)
    i = 0
    while i < len(tagged):
        j = i
        while j < len(tagged) and tagged[j][0] == tagged[i][0]:
            j += 1
        n_pos = sum(1 for _, t in tagged[i:j] if t == 1)
        n_neg = (j - i) - n_pos
        neg_greater -= n_neg
        wins += n_pos * (neg_greater + 0.5 * n_neg)
        i = j
    return wins / (len(pos) * len(neg))


def roc_curve(
    pos: Sequence[float], neg: Sequence[float]
) -> list[tuple[float, float, float]]:
    """Returns ``(threshold, fpr, tpr)`` points at every distinct distance."""
    pos_sorted = sorted(pos)
    neg_sorted = sorted(neg)
    points = [(-math.inf, 0.0, 0.0)]
    thresholds = sorted(set(pos_sorted) | set(neg_sorted))
    ip = ineg = 0
    for t in thresholds:
        while ip < len(pos_sorted) and pos_sorted[ip] <= t:
            ip += 1
        while ineg < len(neg_sorted) and neg_sorted[ineg] <= t:
            ineg += 1
        points.append((t, ineg / len(neg_sorted), ip / len(pos_sorted)))
    return compact_roc(points)


def compact_roc(points: list[tuple[float, float, float]]) -> list[tuple]:
    """Keeps only the corners of the ROC step curve (drops collinear runs).

    A point is dropped when both neighbours share its TPR (horizontal run) or
    both share its FPR (vertical run); the drawn step curve is unchanged.
    """
    if len(points) <= 2:
        return list(points)
    kept = [points[0]]
    for prev, cur, nxt in zip(points, points[1:], points[2:]):
        horizontal = prev[2] == cur[2] == nxt[2]
        vertical = prev[1] == cur[1] == nxt[1]
        if not (horizontal or vertical):
            kept.append(cur)
    kept.append(points[-1])
    return kept


def max_threshold_for_fpr(
    neg: Sequence[float], max_fpr: float, grid: Sequence[float]
) -> float:
    """Largest grid threshold whose FPR does not exceed ``max_fpr`` (NaN if none)."""
    best = math.nan
    n = len(neg)
    for t in grid:
        if n and sum(1 for d in neg if d <= t) / n <= max_fpr:
            best = t
    return best


def threshold_grid(
    start: float = 0.0, stop: float = 1.5, step: float = 0.01
) -> list[float]:
    """Returns an evenly spaced threshold grid rounded to avoid float drift."""
    count = int(round((stop - start) / step)) + 1
    return [round(start + i * step, 10) for i in range(count)]


def sweep(
    pos: Sequence[float], neg: Sequence[float], grid: Sequence[float]
) -> list[dict]:
    """TPR(t) and FPR(t) on a grid, with Wilson bands (rows for a CSV)."""
    pos_sorted = sorted(pos)
    neg_sorted = sorted(neg)
    rows = []
    ip = ineg = 0
    for t in grid:
        while ip < len(pos_sorted) and pos_sorted[ip] <= t:
            ip += 1
        while ineg < len(neg_sorted) and neg_sorted[ineg] <= t:
            ineg += 1
        tl, th = wilson_interval(ip, len(pos_sorted))
        fl, fh = wilson_interval(ineg, len(neg_sorted))
        rows.append(
            {
                "threshold": t,
                "tp": ip,
                "fp": ineg,
                "tpr": ip / len(pos_sorted) if pos_sorted else math.nan,
                "tpr_low": tl,
                "tpr_high": th,
                "fpr": ineg / len(neg_sorted) if neg_sorted else math.nan,
                "fpr_low": fl,
                "fpr_high": fh,
            }
        )
    return rows


# ---------------------------------------------------------------------------
# X1 - errors at the level of the nearest neighbour (what the gateway decides on)
# ---------------------------------------------------------------------------
# The gateway compares a new image only with its nearest stored vector. A pair
# rate (FPR over all pairs of different groups) therefore understates the risk:
# what matters is whether *any* image of another group lies within t.
BOOTSTRAP_REPS = 2000
BOOTSTRAP_SEED = 7


@dataclass(frozen=True)
class NearestByGroup:
    """Per-item nearest distances split by group relation (rows of ``dist``)."""

    groups: tuple[str, ...]
    d_other: tuple[float, ...]  # nearest item of another group
    d_own: tuple[float, ...]  # nearest other item of the same group (inf if alone)

    @property
    def d_nn(self) -> tuple[float, ...]:
        return tuple(min(a, b) for a, b in zip(self.d_other, self.d_own))

    @property
    def nn_same(self) -> tuple[bool, ...]:
        """Whether the overall nearest neighbour is from the own group (ties: no)."""
        return tuple(own < other for own, other in zip(self.d_own, self.d_other))


def nearest_by_group(dist: Any, groups: Sequence[str]) -> NearestByGroup:
    """Nearest distance to another group and within the own group, per item.

    ``dist`` is a square distance matrix (array-like); its diagonal is ignored.
    """
    import numpy as np

    d = np.asarray(dist, dtype=float)
    g = np.asarray([str(x) for x in groups])
    if d.ndim != 2 or d.shape[0] != d.shape[1] or d.shape[0] != len(g):
        raise ValueError("dist must be a square matrix matching groups")
    same = g[:, None] == g[None, :]
    own = same & ~np.eye(len(g), dtype=bool)
    d_other = np.where(same, np.inf, d).min(axis=1)
    d_own = np.where(own, d, np.inf).min(axis=1)
    return NearestByGroup(
        tuple(g.tolist()),
        tuple(float(x) for x in d_other),
        tuple(float(x) for x in d_own),
    )


def nn_indicators(nb: NearestByGroup, t: float) -> dict[str, list[int]]:
    """0/1 indicators per item for the rule ``d <= t`` on the nearest neighbour.

    * ``new_false`` - the item is the first of its group and every other group
      is stored: the nearest stored item is of another group and within t, so
      the gateway rejects or replaces a new image (all items count);
    * ``cat_correct`` / ``cat_wrong`` - every other item is stored: the nearest
      one is of the own group / of another group and within t (only items that
      have another item in their group count; ``-1`` marks the rest).
    """
    new_false, correct, wrong = [], [], []
    for other, own, same, nn in zip(nb.d_other, nb.d_own, nb.nn_same, nb.d_nn):
        new_false.append(int(other <= t))
        if own == math.inf:
            correct.append(-1)
            wrong.append(-1)
            continue
        correct.append(int(same and nn <= t))
        wrong.append(int((not same) and nn <= t))
    return {"new_false": new_false, "cat_correct": correct, "cat_wrong": wrong}


def _multinomial_weights(n_groups: int, reps: int, seed: int) -> Any:
    """Group multiplicities of ``reps`` bootstrap draws of ``n_groups`` groups."""
    import numpy as np

    rng = np.random.default_rng(seed)
    return rng.multinomial(n_groups, [1.0 / n_groups] * n_groups, size=reps)


def group_bootstrap_rate(
    indicators: Sequence[int],
    groups: Sequence[str],
    reps: int = BOOTSTRAP_REPS,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, float]:
    """Proportion of ones with a 95% percentile interval from resampling groups.

    Items marked ``-1`` are left out. Each replicate draws the groups with
    replacement and weights every item by its group's multiplicity, so the
    interval reflects how much the rate varies between objects, not between
    the strongly dependent images of one object.
    """
    import numpy as np

    keys = sorted(set(groups))
    pos = {g: i for i, g in enumerate(keys)}
    hits = np.zeros(len(keys))
    counts = np.zeros(len(keys))
    for value, group in zip(indicators, groups):
        if value < 0:
            continue
        hits[pos[group]] += value
        counts[pos[group]] += 1
    n = int(counts.sum())
    k = int(hits.sum())
    out = {"k": k, "n": n, "value": k / n if n else math.nan}
    weights = _multinomial_weights(len(keys), reps, seed)
    den = weights @ counts
    with np.errstate(invalid="ignore", divide="ignore"):
        boot = (weights @ hits) / den
    boot = boot[den > 0]
    out["ci_low"] = float(np.percentile(boot, 2.5)) if boot.size else math.nan
    out["ci_high"] = float(np.percentile(boot, 97.5)) if boot.size else math.nan
    return out


def nn_rates(
    nb: NearestByGroup,
    thresholds: Sequence[float],
    reps: int = BOOTSTRAP_REPS,
    seed: int = BOOTSTRAP_SEED,
) -> list[dict[str, Any]]:
    """Nearest-neighbour rates with group-bootstrap intervals at each threshold."""
    rows = []
    for t in thresholds:
        ind = nn_indicators(nb, t)
        row: dict[str, Any] = {"threshold": t}
        for name, values in ind.items():
            row[name] = group_bootstrap_rate(values, nb.groups, reps, seed)
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# X2 - pair rates with group-bootstrap bands; cross-validation over groups
# ---------------------------------------------------------------------------
def pair_group_bootstrap(
    pairs: Sequence[tuple[str, str, int, float]],
    thresholds: Sequence[float],
    reps: int = BOOTSTRAP_REPS,
    seed: int = BOOTSTRAP_SEED,
) -> list[dict[str, float]]:
    """TPR(t), FPR(t) of ``d <= t`` with 95% group-bootstrap intervals.

    ``pairs`` holds ``(group_left, group_right, label, distance)``; positives
    lie within one group, negatives across two. A replicate weights a positive
    pair by its group's multiplicity m_g and a negative pair by m_a * m_b,
    which is the pair set of the resampled catalog.
    """
    import numpy as np

    keys = sorted({p[0] for p in pairs} | {p[1] for p in pairs})
    pos = {g: i for i, g in enumerate(keys)}
    G, T = len(keys), len(thresholds)
    th = np.asarray(thresholds, dtype=float)
    p_hit = np.zeros((G, T))
    p_tot = np.zeros(G)
    n_hit = np.zeros((T, G, G))
    n_tot = np.zeros((G, G))
    for gl, gr, label, d in pairs:
        a, b = pos[gl], pos[gr]
        below = (d <= th).astype(float)
        if label:
            if a != b:
                raise ValueError(f"positive pair across groups {gl} and {gr}")
            p_hit[a] += below
            p_tot[a] += 1
        else:
            if a == b:
                raise ValueError(f"negative pair within group {gl}")
            n_hit[:, a, b] += below
            n_hit[:, b, a] += below
            n_tot[a, b] += 1
            n_tot[b, a] += 1
    w = _multinomial_weights(G, reps, seed).astype(float)
    # replicates without any positive (or negative) pair have no rate: skip them
    p_den = w @ p_tot
    n_den = np.einsum("bi,ij,bj->b", w, n_tot, w)
    p_ok, n_ok = p_den > 0, n_den > 0
    tpr_boot = (w[p_ok] @ p_hit) / p_den[p_ok][:, None]

    def pct(values: Any, q: float) -> float:
        return float(np.percentile(values, q)) if len(values) else math.nan

    rows = []
    for j, t in enumerate(thresholds):
        fpr_boot = np.einsum("bi,ij,bj->b", w[n_ok], n_hit[j], w[n_ok]) / n_den[n_ok]
        tp, fp = float(p_hit[:, j].sum()), float(n_hit[j].sum() / 2)
        rows.append(
            {
                "threshold": t,
                "tpr": tp / p_tot.sum(),
                "tpr_boot_low": pct(tpr_boot[:, j], 2.5),
                "tpr_boot_high": pct(tpr_boot[:, j], 97.5),
                "fpr": fp / (n_tot.sum() / 2),
                "fpr_boot_low": pct(fpr_boot, 2.5),
                "fpr_boot_high": pct(fpr_boot, 97.5),
            }
        )
    return rows


def group_kfold(groups: Sequence[str], k: int = 5) -> dict[str, int]:
    """Assigns whole groups to k folds of similar size (GroupKFold's rule).

    Groups go, largest first (ties by name), to the fold with the fewest items
    so far (ties to the lower index). Deterministic, no random seed.
    """
    sizes = Counter(str(g) for g in groups)
    if len(sizes) < k:
        raise ValueError(f"need at least {k} groups, got {len(sizes)}")
    load = [0] * k
    fold: dict[str, int] = {}
    for group, size in sorted(sizes.items(), key=lambda kv: (-kv[1], kv[0])):
        target = min(range(k), key=lambda i: (load[i], i))
        fold[group] = target
        load[target] += size
    return fold


def cv_pair_rule(
    pairs: Sequence[tuple[str, str, int, float]],
    fold_of: Mapping[str, int],
    grid: Sequence[float],
    max_fpr: float,
) -> dict[str, Any]:
    """Cross-validates "largest grid t with pair FPR <= max_fpr" over groups.

    Train pairs have both groups outside the test fold, test pairs both inside;
    pairs that straddle the two are used by neither.
    """
    folds = sorted(set(fold_of.values()))
    per_fold = []
    sums = {"tp": 0, "pos": 0, "fp": 0, "neg": 0}
    for f in folds:

        def part(train: bool) -> tuple[list[float], list[float]]:
            pos_d, neg_d = [], []
            for gl, gr, label, d in pairs:
                inside = (fold_of[gl] == f, fold_of[gr] == f)
                if (not train and all(inside)) or (train and not any(inside)):
                    (pos_d if label else neg_d).append(d)
            return pos_d, neg_d

        train_pos, train_neg = part(True)
        test_pos, test_neg = part(False)
        t = max_threshold_for_fpr(train_neg, max_fpr, grid)
        at = tpr_fpr_at(test_pos, test_neg, t)
        per_fold.append(
            {
                "fold": f,
                "threshold": t,
                "train_fpr": tpr_fpr_at(train_pos, train_neg, t)["fpr"]["value"],
                "test_tpr": at["tpr"],
                "test_fpr": at["fpr"],
            }
        )
        sums["tp"] += at["tpr"]["k"]
        sums["pos"] += at["tpr"]["n"]
        sums["fp"] += at["fpr"]["k"]
        sums["neg"] += at["fpr"]["n"]
    thresholds = [r["threshold"] for r in per_fold]
    return {
        "max_fpr": max_fpr,
        "folds": per_fold,
        "threshold_min": min(thresholds),
        "threshold_max": max(thresholds),
        "pooled_test_tpr": rate(sums["tp"], sums["pos"]),
        "pooled_test_fpr": rate(sums["fp"], sums["neg"]),
    }


def cv_nn_rule(
    nb: NearestByGroup,
    fold_of: Mapping[str, int],
    grid: Sequence[float],
    max_rate: float,
) -> dict[str, Any]:
    """Cross-validates "largest grid t whose new-product false-match rate is at
    most ``max_rate``": t is chosen on the items of k-1 folds and evaluated on
    the items of the held-out fold. Distances to other groups are taken over
    the whole catalog, i.e. for an image arriving at a catalog of full size.
    """
    folds = sorted(set(fold_of.values()))
    per_fold = []
    sums = {"new": 0, "new_n": 0, "ok": 0, "wrong": 0, "cat_n": 0}
    for f in folds:
        train = [i for i, g in enumerate(nb.groups) if fold_of[g] != f]
        test = [i for i, g in enumerate(nb.groups) if fold_of[g] == f]
        t = math.nan
        for cand in grid:
            hits = sum(1 for i in train if nb.d_other[i] <= cand)
            if hits / len(train) <= max_rate:
                t = cand
        ind = nn_indicators(nb, t)
        new = [ind["new_false"][i] for i in test]
        cat = [i for i in test if ind["cat_correct"][i] >= 0]
        ok = sum(ind["cat_correct"][i] for i in cat)
        wrong = sum(ind["cat_wrong"][i] for i in cat)
        per_fold.append(
            {
                "fold": f,
                "threshold": t,
                "test_new_false": rate(sum(new), len(new)),
                "test_cat_correct": rate(ok, len(cat)),
                "test_cat_wrong": rate(wrong, len(cat)),
            }
        )
        sums["new"] += sum(new)
        sums["new_n"] += len(new)
        sums["ok"] += ok
        sums["wrong"] += wrong
        sums["cat_n"] += len(cat)
    thresholds = [r["threshold"] for r in per_fold]
    return {
        "max_rate": max_rate,
        "folds": per_fold,
        "threshold_min": min(thresholds),
        "threshold_max": max(thresholds),
        "pooled_test_new_false": rate(sums["new"], sums["new_n"]),
        "pooled_test_cat_correct": rate(sums["ok"], sums["cat_n"]),
        "pooled_test_cat_wrong": rate(sums["wrong"], sums["cat_n"]),
    }


def describe(values: Sequence[float]) -> dict[str, float]:
    """Mean, median and selected percentiles (linear interpolation)."""
    data = sorted(float(v) for v in values)
    if not data:
        return {"n": 0}

    def pct(q: float) -> float:
        pos = (len(data) - 1) * q
        lo = math.floor(pos)
        hi = math.ceil(pos)
        return data[lo] + (data[hi] - data[lo]) * (pos - lo)

    return {
        "n": len(data),
        "mean": sum(data) / len(data),
        "median": pct(0.5),
        "p10": pct(0.1),
        "p90": pct(0.9),
        "p95": pct(0.95),
        "min": data[0],
        "max": data[-1],
    }


def json_default(value: Any) -> Any:
    """JSON encoder hook: NaN/inf as null-friendly strings, sets as lists."""
    if isinstance(value, set):
        return sorted(value)
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(type(value))


def clean_json(value: Any) -> Any:
    """Replaces NaN and infinities with ``None`` so the output is valid JSON."""
    if isinstance(value, float):
        return None if (math.isnan(value) or math.isinf(value)) else value
    if isinstance(value, dict):
        return {str(k): clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json(v) for v in value]
    return value


def dump_json(path: Path, payload: Any) -> None:
    """Writes pretty JSON with NaN cleaned."""
    path.write_text(
        json.dumps(
            clean_json(payload), indent=2, ensure_ascii=False, default=json_default
        )
        + "\n",
        encoding="utf-8",
    )


def group_index(items: Iterable[ManifestItem]) -> dict[str, list[str]]:
    """Maps group key to the files of that group (for reports and tests)."""
    out: dict[str, list[str]] = defaultdict(list)
    for item in items:
        out[item.group].append(item.file_name)
    return dict(out)
