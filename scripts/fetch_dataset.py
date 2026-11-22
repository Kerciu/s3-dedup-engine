#!/usr/bin/env python3
"""Checks the local evaluation datasets and writes ``.datasets/MANIFEST.json``.

The script never downloads anything. Both datasets require accepting a licence
on the publisher's page (Kaggle account for the Near Duplicate Dataset, Meta
licence form for DISC2021), so the files have to be fetched by hand. The script
only inspects what is already on disk:

* ``.datasets/crystal0801-near-duplicate-dataset/`` - Kaggle Near Duplicate
  Dataset (CC BY-NC 4.0), JPEG files named ``{group} ({n}).jpg``;
* ``.datasets/meta/refs_50k_0/*.zip`` - one DISC2021 reference archive;
* ``.datasets/meta/dev_queries_50k_0/*.zip`` - one DISC2021 dev query archive;
* ``.datasets/meta/dev_queries_groundtruth.csv`` - dev ground truth.

For every part it counts files, hashes archives with SHA-256 and records the
result in the manifest. When something is missing it prints manual download
instructions with the publisher URLs and exits with code 2.

Usage::

    python -I scripts/fetch_dataset.py            # check and hash archives
    python -I scripts/fetch_dataset.py --no-hash  # skip SHA-256 of large ZIPs
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
CRYSTAL_DIR = "crystal0801-near-duplicate-dataset"
CRYSTAL_PATTERN = re.compile(r"^(\d+) \((\d+)\)(?: clone)?$", re.IGNORECASE)
META_DIR = "meta"
REFS_DIR = "refs_50k_0"
QUERIES_DIR = "dev_queries_50k_0"
GROUND_TRUTH = "dev_queries_groundtruth.csv"
HASH_BLOCK = 1024 * 1024

SOURCES = {
    "crystal0801": {
        "name": "Near Duplicate Dataset (Kaggle, CC BY-NC 4.0)",
        "url": "https://www.kaggle.com/datasets/crystal0801/near-duplicate-dataset",
        "steps": [
            "Sign in to Kaggle and download the archive from the dataset page.",
            f"Unpack it so that the JPEG files end up under .datasets/{CRYSTAL_DIR}/.",
        ],
    },
    "disc2021": {
        "name": "DISC2021 - Image Similarity Dataset (Meta AI)",
        "url": "https://ai.meta.com/datasets/disc21-downloads/",
        "paper": "https://arxiv.org/abs/2106.09672",
        "steps": [
            "Accept the licence on the download page and fetch: one reference "
            "archive (refs_50k_0), the dev query archive (dev_queries_50k_0) "
            "and the dev ground-truth CSV.",
            f"Place each ZIP unchanged in .datasets/{META_DIR}/{REFS_DIR}/ and "
            f".datasets/{META_DIR}/{QUERIES_DIR}/ (do not unpack).",
            f"Save the CSV as .datasets/{META_DIR}/{GROUND_TRUTH}.",
        ],
    },
}


def repo_root(start: Path) -> Path:
    """Returns the repository root (the directory holding services/gateway)."""
    for candidate in [start, *start.parents]:
        if (candidate / "services" / "gateway").is_dir():
            return candidate
    raise FileNotFoundError("run the script from inside the s3-dedup-engine repository")


def sha256_file(path: Path) -> str:
    """Returns the hex SHA-256 of a file read in large blocks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(HASH_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()


def cached_hash(path: Path, previous: dict[str, Any]) -> str | None:
    """Reuses a hash from the old manifest when size and mtime are unchanged."""
    entry = previous.get(path.name)
    if not entry:
        return None
    stat = path.stat()
    if entry.get("size_bytes") == stat.st_size and entry.get("mtime") == int(
        stat.st_mtime
    ):
        return entry.get("sha256")
    return None


def check_crystal(root: Path) -> dict[str, Any]:
    """Counts the Near Duplicate Dataset images and their object groups."""
    folder = root / CRYSTAL_DIR
    report: dict[str, Any] = {"path": str(folder), "present": folder.is_dir()}
    if not report["present"]:
        return report
    images = [
        p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    ]
    groups: set[str] = set()
    unmatched: list[str] = []
    clones: list[str] = []
    for path in images:
        match = CRYSTAL_PATTERN.match(path.stem)
        if match is None:
            unmatched.append(path.name)
            continue
        groups.add(match.group(1))
        if path.stem.lower().endswith(" clone"):
            clones.append(path.name)
    report.update(
        {
            "image_count": len(images),
            "group_count": len(groups),
            "clone_files": sorted(clones),
            "unmatched_files": sorted(unmatched),
            "total_bytes": sum(p.stat().st_size for p in images),
        }
    )
    report["present"] = bool(images)
    return report


def zip_summary(path: Path, hash_archives: bool, previous: dict[str, Any]) -> dict:
    """Lists image members of one archive and optionally hashes it."""
    stat = path.stat()
    with zipfile.ZipFile(path) as archive:
        members = [
            n
            for n in archive.namelist()
            if not n.endswith("/") and Path(n).suffix.lower() in IMAGE_EXTS
        ]
    stems = sorted(Path(n).stem for n in members)
    entry: dict[str, Any] = {
        "file": path.name,
        "size_bytes": stat.st_size,
        "mtime": int(stat.st_mtime),
        "image_members": len(members),
        "first_member": stems[0] if stems else None,
        "last_member": stems[-1] if stems else None,
    }
    if hash_archives:
        entry["sha256"] = cached_hash(path, previous) or sha256_file(path)
    return entry


def check_disc(
    root: Path, hash_archives: bool, previous: dict[str, Any]
) -> dict[str, Any]:
    """Checks the DISC2021 archives and the ground-truth file."""
    meta = root / META_DIR
    report: dict[str, Any] = {"path": str(meta)}
    for key, sub in (("refs", REFS_DIR), ("queries", QUERIES_DIR)):
        folder = meta / sub
        zips = sorted(folder.glob("*.zip")) if folder.is_dir() else []
        report[key] = {
            "path": str(folder),
            "present": bool(zips),
            "archives": [zip_summary(z, hash_archives, previous) for z in zips],
        }
    truth = meta / GROUND_TRUTH
    gt: dict[str, Any] = {"path": str(truth), "present": truth.is_file()}
    if gt["present"]:
        with truth.open(encoding="utf-8", newline="") as handle:
            rows = [row for row in csv.reader(handle) if row]
        header = bool(rows) and not re.match(r"^Q\d+$", rows[0][0].strip())
        if header:
            rows = rows[1:]
        pairs = [(r[0].strip(), r[1].strip()) for r in rows if len(r) >= 2 and r[1]]
        queries = [q for q, _ in pairs]
        gt.update(
            {
                "has_header": header,
                "pairs": len(pairs),
                "unique_queries": len(set(queries)),
                "first_query": min(queries) if queries else None,
                "last_query": max(queries) if queries else None,
                "sha256": sha256_file(truth),
            }
        )
    report["ground_truth"] = gt
    return report


def missing_parts(crystal: dict[str, Any], disc: dict[str, Any]) -> list[str]:
    """Returns the source keys whose files are missing."""
    missing = []
    if not crystal.get("present"):
        missing.append("crystal0801")
    if not (
        disc["refs"]["present"]
        and disc["queries"]["present"]
        and disc["ground_truth"]["present"]
    ):
        missing.append("disc2021")
    return missing


def print_instructions(missing: list[str]) -> None:
    """Prints manual download steps for every missing dataset."""
    print(
        "\nMissing datasets - download them by hand (nothing is fetched automatically):"
    )
    for key in missing:
        source = SOURCES[key]
        print(f"\n* {source['name']}\n  {source['url']}")
        if "paper" in source:
            print(f"  paper: {source['paper']}")
        for step in source["steps"]:
            print(f"  - {step}")


def main() -> int:
    """Checks the datasets, writes the manifest and prints a short summary."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--no-hash", action="store_true", help="skip SHA-256 of the DISC2021 ZIPs"
    )
    parser.add_argument(
        "--root", type=Path, default=None, help="override the .datasets directory"
    )
    args = parser.parse_args()

    datasets = args.root or repo_root(Path(__file__).resolve().parent) / ".datasets"
    manifest_path = datasets / "MANIFEST.json"
    previous: dict[str, Any] = {}
    if manifest_path.is_file():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for part in ("refs", "queries"):
            for entry in old.get("disc2021", {}).get(part, {}).get("archives", []):
                previous[entry["file"]] = entry

    crystal = check_crystal(datasets)
    disc = check_disc(datasets, not args.no_hash, previous)
    missing = missing_parts(crystal, disc)
    manifest = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "datasets_dir": str(datasets),
        "crystal0801": crystal,
        "disc2021": disc,
        "missing": missing,
        "sources": SOURCES,
    }
    if datasets.is_dir():
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"wrote {manifest_path}")

    print(
        f"crystal0801: {crystal.get('image_count', 0)} images, "
        f"{crystal.get('group_count', 0)} groups, clones={crystal.get('clone_files', [])}"
    )
    for part in ("refs", "queries"):
        for entry in disc[part]["archives"]:
            print(
                f"disc2021 {part}: {entry['file'][:24]}... "
                f"{entry['image_members']} images "
                f"({entry['first_member']}..{entry['last_member']}) "
                f"sha256={entry.get('sha256', 'skipped')[:16]}"
            )
    gt = disc["ground_truth"]
    if gt["present"]:
        print(
            f"disc2021 ground truth: {gt['pairs']} pairs, "
            f"queries {gt['first_query']}..{gt['last_query']}, header={gt['has_header']}"
        )
    if missing:
        print_instructions(missing)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
