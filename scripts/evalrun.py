"""Runner for ``eval_meta.ipynb``: clean state, gateway calls and result export.

The decisions about the sample and the labels live in ``evalkit.py``; this
module only drives the external systems:

* clears the LocalStack bucket and table (boto3) and truncates
  ``image_embeddings`` (psycopg) before every run - no schema changes (E7);
* extracts one batch at a time from the DISC2021 ZIPs and runs the host
  gateway ``go run ./cmd/gateway --list ... --threshold ... --workers ...``;
* reads ``events.jsonl``/``metrics.yaml`` of each gateway call and only the
  lines of ``ai-events.jsonl`` appended during the run (E8);
* writes ``manifest.csv``, ``events_labeled.csv``, ``summary.json`` and
  ``run_meta.json`` under ``results/eval_meta/<mode>/<timestamp>/`` (E6, E9).

Production code under ``services/`` is never modified.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

import evalkit as ek

LOCALSTACK = "http://localhost:4566"
REGION = "eu-central-1"
BUCKET = "raw-tickets-bucket"
TABLE = "ticket-hashes"
# Compose publishes PostgreSQL on 55432: a PostgreSQL installed on the host
# usually holds 5432 and would answer instead of the container.
PG_DSN = os.environ.get("EVAL_PG_DSN", "postgresql://dedup:dedup@localhost:55432/dedup")
PG_TABLE = "image_embeddings"
COMPOSE_FILE = Path("infra") / "docker" / "docker-compose.yml"


def repo_root(start: Path | None = None) -> Path:
    """Returns the repository root that contains services/gateway/cmd/gateway."""
    start = (start or Path.cwd()).resolve()
    for candidate in [start, *start.parents]:
        if (candidate / "services" / "gateway" / "cmd" / "gateway").is_dir():
            return candidate
    raise FileNotFoundError("run from inside the s3-dedup-engine repository")


@dataclass
class Paths:
    """Filesystem locations used by the evaluation."""

    root: Path
    meta: Path = field(init=False)
    gateway: Path = field(init=False)
    work: Path = field(init=False)
    results: Path = field(init=False)
    ai_events: Path = field(init=False)

    def __post_init__(self) -> None:
        self.meta = self.root / ".datasets" / "meta"
        self.gateway = self.root / "services" / "gateway"
        self.work = self.meta / ".eval_work"
        self.results = self.root / "results" / "eval_meta"
        self.ai_events = self.gateway / "dedup-log" / "ai-events.jsonl"

    def archive(self, source: str) -> Path:
        """Returns the single ZIP of ``refs`` or ``queries``."""
        folder = self.meta / ("refs_50k_0" if source == "refs" else "dev_queries_50k_0")
        zips = sorted(folder.glob("*.zip"))
        if not zips:
            raise FileNotFoundError(f"no ZIP in {folder}; run scripts/fetch_dataset.py")
        return zips[0]


# ---------------------------------------------------------------------------
# Sample preparation
# ---------------------------------------------------------------------------
def list_members(zip_path: Path) -> list[str]:
    """Lists image members of an archive without extracting it."""
    with zipfile.ZipFile(zip_path) as archive:
        return [
            name
            for name in archive.namelist()
            if not name.endswith("/") and Path(name).suffix.lower() in ek.IMAGE_EXTS
        ]


def build_manifest(paths: Paths, config: ek.SampleConfig) -> ek.Sample:
    """Draws the sample and fills SHA-256 and size from the archive bytes (E4)."""
    refs_zip, queries_zip = paths.archive("refs"), paths.archive("queries")
    truth = ek.load_ground_truth(paths.meta / "dev_queries_groundtruth.csv")
    sample = ek.build_sample(
        list_members(refs_zip), list_members(queries_zip), truth, config
    )
    filled: list[ek.ManifestItem] = []
    by_source: dict[str, list[ek.ManifestItem]] = defaultdict(list)
    for item in sample.items:
        by_source[item.source].append(item)
    digests: dict[tuple[str, str], tuple[str, int]] = {}
    for source, items in by_source.items():
        with zipfile.ZipFile(paths.archive(source)) as archive:
            for item in items:
                key = (source, item.member)
                if key not in digests:
                    data = archive.read(item.member)
                    digests[key] = (ek.sha256_bytes(data), len(data))
    for item in sample.items:
        digest, size = digests[(item.source, item.member)]
        filled.append(
            ek.ManifestItem(**{**asdict(item), "sha256": digest, "size_bytes": size})
        )
    sample.items = filled
    return sample


def extract(items: Sequence[ek.ManifestItem], paths: Paths, batch_dir: Path) -> Path:
    """Extracts a batch and writes the gateway path list (``paths.txt``)."""
    if batch_dir.exists():
        shutil.rmtree(batch_dir)
    batch_dir.mkdir(parents=True)
    by_source: dict[str, list[ek.ManifestItem]] = defaultdict(list)
    for item in items:
        by_source[item.source].append(item)
    for source, group in by_source.items():
        with zipfile.ZipFile(paths.archive(source)) as archive:
            for item in group:
                with (
                    archive.open(item.member) as src,
                    (batch_dir / item.file_name).open("wb") as dst,
                ):
                    shutil.copyfileobj(src, dst)
    list_path = batch_dir / "paths.txt"
    list_path.write_text(
        "\n".join(str((batch_dir / i.file_name).resolve()) for i in items) + "\n",
        encoding="utf-8",
    )
    return list_path


# ---------------------------------------------------------------------------
# E7 - clean state
# ---------------------------------------------------------------------------
def aws_clients():
    """boto3 clients for the LocalStack endpoint used by the gateway."""
    import boto3

    kwargs = {
        "endpoint_url": LOCALSTACK,
        "region_name": REGION,
        "aws_access_key_id": "test",
        "aws_secret_access_key": "test",
    }
    return boto3.client("s3", **kwargs), boto3.client("dynamodb", **kwargs)


def reset_state() -> dict[str, int]:
    """Empties the bucket and the table and truncates the embeddings table.

    Only data is removed: the bucket, the table and the PostgreSQL schema with
    its HNSW index stay as created by the stack.
    """
    import psycopg

    s3, dynamo = aws_clients()
    removed_objects = 0
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        keys = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
        for start in range(0, len(keys), 1000):
            chunk = keys[start : start + 1000]
            s3.delete_objects(Bucket=BUCKET, Delete={"Objects": chunk, "Quiet": True})
            removed_objects += len(chunk)
    removed_items = 0
    scan = dynamo.get_paginator("scan").paginate(
        TableName=TABLE, ProjectionExpression="PK, SK"
    )
    for page in scan:
        items = page.get("Items", [])
        for start in range(0, len(items), 25):
            chunk = items[start : start + 25]
            requests = [
                {"DeleteRequest": {"Key": {"PK": it["PK"], "SK": it["SK"]}}}
                for it in chunk
            ]
            pending = {TABLE: requests}
            while pending:
                response = dynamo.batch_write_item(RequestItems=pending)
                pending = response.get("UnprocessedItems") or {}
            removed_items += len(chunk)
    with psycopg.connect(PG_DSN, autocommit=True) as conn:
        rows_before = conn.execute(f"SELECT count(*) FROM {PG_TABLE}").fetchone()[0]
        conn.execute(f"TRUNCATE {PG_TABLE}")
        rows_after = conn.execute(f"SELECT count(*) FROM {PG_TABLE}").fetchone()[0]
    left_objects = s3.list_objects_v2(Bucket=BUCKET).get("KeyCount", 0)
    left_items = dynamo.scan(TableName=TABLE, Select="COUNT").get("Count", 0)
    if left_objects or left_items or rows_after:
        raise RuntimeError(
            f"state not clean: objects={left_objects} items={left_items} rows={rows_after}"
        )
    return {
        "removed_objects": removed_objects,
        "removed_items": removed_items,
        "truncated_rows": int(rows_before),
    }


# ---------------------------------------------------------------------------
# Gateway calls
# ---------------------------------------------------------------------------
def _log_dirs(paths: Paths) -> set[Path]:
    root = paths.gateway / "dedup-log"
    return {p for p in root.iterdir() if p.is_dir()} if root.is_dir() else set()


def run_gateway(
    paths: Paths,
    list_path: Path,
    threshold: float,
    workers: int,
    on_progress: Callable[[list[dict]], None] | None = None,
) -> Path:
    """Runs the host gateway on a path list and returns its log directory.

    Exit codes 0 and 1 are both a completed run (1 = at least one ``failed``
    file). The log directory has one-second resolution, so the call waits
    until the next full second before starting.
    """
    before = _log_dirs(paths)
    time.sleep(1.05 - (time.time() % 1.0))
    cmd = [
        "go",
        "run",
        "./cmd/gateway",
        "--list",
        str(list_path.resolve()),
        "--threshold",
        str(threshold),
        "--workers",
        str(workers),
    ]
    proc = subprocess.Popen(
        cmd,
        cwd=paths.gateway,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    log_dir: Path | None = None
    seen = 0
    assert proc.stdout is not None
    output: list[str] = []
    while True:
        line = proc.stdout.readline()
        if line:
            output.append(line)
        if log_dir is None:
            created = _log_dirs(paths) - before
            if created:
                log_dir = max(created, key=lambda p: p.stat().st_mtime)
        if log_dir is not None and on_progress is not None:
            events = ek.read_jsonl(log_dir / "events.jsonl")
            if len(events) != seen:
                seen = len(events)
                on_progress(events)
        if not line and proc.poll() is not None:
            break
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"gateway exited with {proc.returncode}:\n{''.join(output[-40:])}"
        )
    if log_dir is None:
        created = _log_dirs(paths) - before
        if not created:
            raise RuntimeError("gateway did not create a dedup-log directory")
        log_dir = max(created, key=lambda p: p.stat().st_mtime)
    (log_dir / "console.txt").write_text("".join(output), encoding="utf-8")
    return log_dir


def read_snapshot(log_dir: Path) -> dict[str, Any]:
    """Reads ``metrics.yaml`` (falls back to ``summary.json``)."""
    import yaml

    metrics = log_dir / "metrics.yaml"
    if metrics.is_file():
        return yaml.safe_load(metrics.read_text(encoding="utf-8")) or {}
    summary = log_dir / "summary.json"
    return json.loads(summary.read_text(encoding="utf-8")) if summary.is_file() else {}


# ---------------------------------------------------------------------------
# Run metadata
# ---------------------------------------------------------------------------
def _cmd(args: Sequence[str], cwd: Path | None = None, timeout: int = 60) -> str:
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return (done.stdout or done.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unavailable: {exc}"


def _memory_bytes() -> int | None:
    if sys.platform == "win32":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = Status()
        status.dwLength = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return int(status.ullTotalPhys)
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


def _cpu_name() -> str:
    if sys.platform == "win32":
        out = _cmd(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_Processor).Name",
            ]
        )
        return out.splitlines()[0].strip() if out else platform.processor()
    return platform.processor()


def _versions(modules: Sequence[str]) -> dict[str, str]:
    from importlib import metadata

    out = {}
    for name in modules:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = "not installed"
    return out


def run_meta(paths: Paths, params: dict[str, Any]) -> dict[str, Any]:
    """Collects commit, parameters, versions, hardware and ``docker compose ps``."""
    root = paths.root
    weights = _cmd(
        [
            "docker",
            "exec",
            "s3-dedup-ai-worker",
            "python",
            "-c",
            "import hashlib,torch;from huggingface_hub import hf_hub_download as d;"
            "from const.sscd import SSCD_REPO_ID as r,SSCD_MODEL_FILENAME as f,"
            "SSCD_REVISION as v;p=d(r,f,revision=v);"
            "print(torch.__version__, hashlib.sha256(open(p,'rb').read()).hexdigest())",
        ],
        timeout=120,
    )
    pgvector = _cmd(
        [
            "docker",
            "exec",
            "s3-dedup-postgres",
            "psql",
            "-U",
            "dedup",
            "-d",
            "dedup",
            "-tAc",
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'",
        ]
    )
    return {
        "date": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "commit": _cmd(["git", "rev-parse", "HEAD"], cwd=root),
        "dirty_files": _cmd(["git", "status", "--porcelain"], cwd=root).splitlines(),
        "params": params,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu": _cpu_name(),
        "logical_cpus": os.cpu_count(),
        "ram_bytes": _memory_bytes(),
        "go": _cmd(["go", "version"], cwd=paths.gateway),
        "libraries": _versions(
            ["numpy", "pandas", "matplotlib", "boto3", "psycopg", "PyYAML"]
        ),
        "ai_worker_torch_and_weights_sha256": weights,
        "pgvector_extversion": pgvector,
        "docker_info": _cmd(
            [
                "docker",
                "info",
                "--format",
                "{{.ServerVersion}} cpus={{.NCPU}} mem={{.MemTotal}}",
            ]
        ),
        "docker_compose_ps": _cmd(
            ["docker", "compose", "-f", str(COMPOSE_FILE), "ps", "--format", "json"],
            cwd=root,
        ),
    }


# ---------------------------------------------------------------------------
# One evaluation run
# ---------------------------------------------------------------------------
@dataclass
class RunConfig:
    """Parameters of one run (mode A or B)."""

    mode: str
    sample: ek.SampleConfig
    threshold: float = 0.60
    workers: int = 10
    batch_size: int = 400
    repeat: int = 0


def execute_run(
    paths: Paths,
    sample: ek.Sample,
    cfg: RunConfig,
    out_dir: Path,
    on_progress: Callable[[list[dict], dict], None] | None = None,
    extracted: dict[str, Path] | None = None,
) -> dict[str, Any]:
    """Resets the state, processes the phases and writes all result files.

    ``extracted={"dir": path}`` (mode B) points to the whole sample unpacked
    once, so repeated runs only write a new path list in their own order.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = sample.by_file()
    ek.write_manifest(out_dir / "manifest.csv", sample.items)
    params = {
        "mode": cfg.mode,
        **asdict(cfg.sample),
        "threshold": cfg.threshold,
        "workers": cfg.workers,
        "batch_size": cfg.batch_size,
        "repeat": cfg.repeat,
        "truth_range": list(sample.truth_range),
        "candidate_queries": sample.candidate_queries,
        "distractor_pool": sample.distractor_pool,
        "background_pool": sample.background_pool,
        "cohort_counts": sample.counts(),
    }
    reset = reset_state()
    meta = run_meta(paths, params)
    meta["reset"] = reset
    ai_start = ek.count_lines(paths.ai_events)
    all_events: list[dict] = []
    snapshots: list[dict] = []
    batch_info: dict[str, dict[str, Any]] = {}
    log_dirs: list[str] = []
    batch_no = 0
    for phase, items in ek.phase_order(
        sample.items, cfg.sample.seed + cfg.repeat, cfg.mode
    ):
        for batch in ek.batches(items, cfg.batch_size if cfg.mode == "A" else 0):
            batch_dir = paths.work / f"{cfg.mode}_{phase}_{batch_no:03d}"
            reuse = extracted is not None and cfg.mode == "B"
            if reuse:
                # mode B: files were extracted once; only the order changes
                list_path = extracted["dir"] / f"paths_r{cfg.repeat}_{batch_no:03d}.txt"
                lines = [str((extracted["dir"] / i.file_name).resolve()) for i in batch]
                list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            else:
                list_path = extract(batch, paths, batch_dir)
            try:
                previous = list(all_events)

                def progress(events: list[dict]) -> None:
                    if on_progress is not None:
                        on_progress(
                            previous + events, {"phase": phase, "batch": batch_no}
                        )

                log_dir = run_gateway(
                    paths, list_path, cfg.threshold, cfg.workers, progress
                )
            finally:
                if not reuse:
                    shutil.rmtree(batch_dir, ignore_errors=True)
            events = ek.read_jsonl(log_dir / "events.jsonl")
            for event in events:
                batch_info[event.get("file", "")] = {"phase": phase, "batch": batch_no}
            all_events.extend(events)
            snapshots.append(read_snapshot(log_dir))
            try:
                log_dirs.append(
                    log_dir.resolve().relative_to(paths.root.resolve()).as_posix()
                )
            except ValueError:
                log_dirs.append(str(log_dir))
            batch_no += 1
    time.sleep(1.0)  # let the AI worker flush its last lines
    ai_rows = ek.read_jsonl(paths.ai_events, ai_start)
    ai_by_key = ek.ai_events_by_key(ai_rows)
    labeled = ek.label_events(all_events, manifest)
    rows = ek.labeled_rows(labeled, ai_by_key, batch_info, manifest)
    ek.write_rows(out_dir / "events_labeled.csv", rows)
    with (out_dir / "events_raw.jsonl").open("w", encoding="utf-8") as handle:
        for event in all_events:
            handle.write(json.dumps(event) + "\n")
    with (out_dir / "ai_events.jsonl").open("w", encoding="utf-8") as handle:
        for row in ai_rows:
            handle.write(json.dumps(row) + "\n")
    summary = {
        "mode": cfg.mode,
        "seed": cfg.sample.seed,
        "repeat": cfg.repeat,
        "threshold": cfg.threshold,
        "workers": cfg.workers,
        "gateway_totals": ek.aggregate_snapshots(snapshots),
        "label_matrix": ek.label_matrix(labeled),
        "outcome_matrix": ek.outcome_matrix(labeled),
        "rates": ek.system_rates(labeled),
        "finops_inputs": ek.finops_inputs(rows),
        "ai_events_matched": sum(1 for r in rows if r["ai_status"]),
        "hash_rep_unresolved": sum(1 for r in labeled if not r.rep_resolved),
        "truth_range": list(sample.truth_range),
        "log_dirs": log_dirs,
    }
    ek.dump_json(out_dir / "summary.json", summary)
    meta["finished"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    # intra-op threads the worker actually used (K11), one value per request
    meta["ai_worker_torch_threads"] = sorted(
        {int(r["torch_threads"]) for r in ai_rows if "torch_threads" in r}
    )
    ek.dump_json(out_dir / "run_meta.json", meta)
    return summary


def timestamp() -> str:
    """Directory-friendly local timestamp."""
    return dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def label_signature(out_dir: Path) -> list[tuple[str, str, str]]:
    """Sorted (file, outcome, label) triples used for the determinism check."""
    import csv

    with (out_dir / "events_labeled.csv").open(encoding="utf-8", newline="") as handle:
        return sorted(
            (r["file"], r["outcome"], r["label"]) for r in csv.DictReader(handle)
        )
