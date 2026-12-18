#!/usr/bin/env python3
"""Perceptual-hash baseline for the SSCD threshold analysis (X3).

Section 2.4.4 of the thesis argues that perceptual hashes do not suffice for
near-duplicate detection. This script measures that claim on the same images
and with the same definitions as ``tune_threshold.ipynb``:

* Near Duplicate Dataset: all pairs of the 456 photos (positive = same group),
  plus the nearest-neighbour rates of ``evalkit.nn_rates`` (X1);
* DISC2021 sample (seed 7): positives (query, its reference); negatives are the
  nearest wrong reference of each positive query and the nearest reference of
  each distractor, *under the method's own distance*, so that every method
  faces its own hardest negatives.

pHash and dHash use 64-bit hashes (``imagehash``, hash size 8); their distance
is the Hamming distance divided by 64. SSCD rows are recomputed here from the
cached embeddings of ``tune_threshold.ipynb``, so the comparison table comes
from one run.

Usage (from services/ai_worker)::

    uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/baseline_phash.py
"""

from __future__ import annotations

import datetime as dt
import io
import platform
import re
import sys
import zipfile
from collections import defaultdict
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import evalkit as ek  # noqa: E402
import evalrun as er  # noqa: E402
import imagehash  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from PIL import Image  # noqa: E402

SEED = 7
HASH_BITS = 64
TUNE = ROOT / "results" / "tune_threshold"
OUT = ROOT / "results" / "baseline_phash"
CRYSTAL = ROOT / ".datasets" / "crystal0801-near-duplicate-dataset"
NAME_PATTERN = re.compile(r"^(\d+) \((\d+)\)(?: clone)?$", re.IGNORECASE)
REPORTED = [0.10, 0.25, 0.40, 0.60]
SSCD_GRID = ek.threshold_grid(0.0, 1.5, 0.01)
HASH_GRID = [k / HASH_BITS for k in range(HASH_BITS + 1)]
NN_TARGETS = (0.01, 0.05)  # tolerated share of new products matched to another
PAIR_TARGETS = (0.01, 0.001)


def crystal_photos() -> list[tuple[Path, str]]:
    """Photos and groups in the order of ``embeddings_files.csv``."""
    groups: dict[str, list[Path]] = defaultdict(list)
    for path in CRYSTAL.rglob("*"):
        match = NAME_PATTERN.match(path.stem)
        if path.is_file() and path.suffix.lower() == ".jpg" and match:
            groups[match.group(1)].append(path)
    photos = [(p, g) for g in groups for p in sorted(groups[g], key=lambda q: q.name)]
    cached = pd.read_csv(TUNE / "embeddings_files.csv", dtype=str)
    if [p.name for p, _ in photos] != cached["file"].tolist():
        raise SystemExit("photo order differs from tune_threshold; rerun the notebook")
    return photos


def hash_bits(image: Image.Image) -> dict[str, np.ndarray]:
    return {
        "phash": imagehash.phash(image).hash.flatten(),
        "dhash": imagehash.dhash(image).hash.flatten(),
    }


def hamming_matrix(bits: np.ndarray) -> np.ndarray:
    """Pairwise normalised Hamming distances of boolean rows."""
    b = bits.astype(np.int32)
    same = b @ b.T + (1 - b) @ (1 - b).T
    return (HASH_BITS - same) / HASH_BITS


def cosine_matrix(vectors: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(vectors, axis=1)
    return 1.0 - (vectors @ vectors.T) / np.outer(n, n)


def crystal_report(dist: np.ndarray, groups: list[str], grid: list[float]) -> dict:
    iu = np.triu_indices(len(groups), k=1)
    g = np.asarray(groups)
    label = (g[iu[0]] == g[iu[1]]).astype(int)
    d = dist[iu]
    pos, neg = d[label == 1].tolist(), d[label == 0].tolist()
    limits = {}
    for max_fpr in PAIR_TARGETS:
        t = ek.max_threshold_for_fpr(neg, max_fpr, grid)
        limits[f"fpr_le_{max_fpr:g}"] = {
            "threshold": t,
            **(ek.tpr_fpr_at(pos, neg, t) if t == t else {}),
        }
    nb = ek.nearest_by_group(dist, groups)
    nn_limits = {}
    for target in NN_TARGETS:
        t = max(
            (c for c in grid if np.mean(np.asarray(nb.d_other) <= c) <= target),
            default=float("nan"),
        )
        row = ek.nn_rates(nb, [t])[0] if t == t else {}
        nn_limits[f"new_false_le_{target:g}"] = {"threshold": t, **row}
    return {
        "pairs": {"positive": len(pos), "negative": len(neg)},
        "auc": ek.roc_auc(pos, neg),
        "max_threshold_for_fpr": limits,
        "max_threshold_for_new_false": nn_limits,
    }


def disc_pairs(dist_q_r: np.ndarray, queries: list, ref_groups: np.ndarray) -> tuple:
    pos, neg = [], []
    for qi, item in enumerate(queries):
        row = dist_q_r[qi]
        if item.cohort == "augmented":
            own = int(np.where(ref_groups == item.group)[0][0])
            pos.append(float(row[own]))
            other = row.copy()
            other[own] = np.inf
            neg.append(float(other.min()))
        else:
            neg.append(float(row.min()))
    return pos, neg


def disc_report(pos: list[float], neg: list[float], grid: list[float]) -> dict:
    out = {"pairs": {"positive": len(pos), "negative": len(neg)}}
    out["auc"] = ek.roc_auc(pos, neg)
    for name, max_fpr in (("fpr_zero", 0.0), ("fpr_le_0.01", 0.01)):
        t = ek.max_threshold_for_fpr(neg, max_fpr, grid)
        out[name] = {"threshold": t, **(ek.tpr_fpr_at(pos, neg, t) if t == t else {})}
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # --- Near Duplicate Dataset
    photos = crystal_photos()
    groups = [g for _, g in photos]
    bits: dict[str, list] = {"phash": [], "dhash": []}
    for path, _ in photos:
        with Image.open(path) as image:
            for name, value in hash_bits(image).items():
                bits[name].append(value)
    dist = {name: hamming_matrix(np.stack(rows)) for name, rows in bits.items()}
    dist["sscd"] = cosine_matrix(np.load(TUNE / "embeddings.npy"))
    grids = {"sscd": SSCD_GRID, "phash": HASH_GRID, "dhash": HASH_GRID}
    crystal = {m: crystal_report(dist[m], groups, grids[m]) for m in grids}
    nn_rows = []
    for method in ("phash", "dhash"):
        nb = ek.nearest_by_group(dist[method], groups)
        for row in ek.nn_rates(nb, HASH_GRID):
            nn_rows.append(
                {
                    "method": method,
                    "threshold": row["threshold"],
                    **{f"{k}": row[k]["value"] for k in ("new_false", "cat_correct")},
                }
            )
    pd.DataFrame(nn_rows).to_csv(OUT / "crystal_nn_sweep.csv", index=False)

    # --- DISC2021 sample (seed 7)
    paths = er.Paths(ROOT)
    sample = er.build_manifest(paths, ek.SampleConfig(seed=SEED))
    items = [i for i in sample.items if i.cohort in ("ref", "augmented", "distractor")]
    cached = pd.read_csv(TUNE / "disc_embeddings_files.csv", dtype=str)
    if [i.file_name for i in items] != cached["file"].tolist():
        raise SystemExit("DISC sample differs from tune_threshold; rerun the notebook")
    disc_bits: dict[str, list] = {"phash": [], "dhash": []}
    archives = {s: zipfile.ZipFile(paths.archive(s)) for s in ("refs", "queries")}
    try:
        for item in items:
            data = archives[item.source].read(item.member)
            with Image.open(io.BytesIO(data)) as image:
                for name, value in hash_bits(image).items():
                    disc_bits[name].append(value)
    finally:
        for archive in archives.values():
            archive.close()
    is_ref = np.array([i.cohort == "ref" for i in items])
    refs = [i for i in items if i.cohort == "ref"]
    queries = [i for i in items if i.cohort != "ref"]
    ref_groups = np.array([i.group for i in refs])
    disc_dist = {
        name: hamming_matrix(np.stack(rows))[~is_ref][:, is_ref]
        for name, rows in disc_bits.items()
    }
    disc_dist["sscd"] = cosine_matrix(np.load(TUNE / "disc_embeddings.npy"))[~is_ref][
        :, is_ref
    ]
    disc = {}
    for method, grid in grids.items():
        pos, neg = disc_pairs(disc_dist[method], queries, ref_groups)
        disc[method] = disc_report(pos, neg, grid)

    # --- comparison table (one row per method)
    rows = []
    for method in ("sscd", "phash", "dhash"):
        c, d = crystal[method], disc[method]
        pair1 = c["max_threshold_for_fpr"]["fpr_le_0.01"]
        nn5 = c["max_threshold_for_new_false"]["new_false_le_0.05"]
        rows.append(
            {
                "method": method,
                "crystal_auc": c["auc"],
                "crystal_t_fpr_le_1pct": pair1["threshold"],
                "crystal_tpr_at_fpr_le_1pct": pair1.get("tpr", {}).get("value"),
                "crystal_t_new_false_le_5pct": nn5["threshold"],
                "crystal_cat_correct_at_new_false_le_5pct": nn5.get(
                    "cat_correct", {}
                ).get("value"),
                "disc_auc": d["auc"],
                "disc_t_fpr_zero": d["fpr_zero"]["threshold"],
                "disc_tpr_at_fpr_zero": d["fpr_zero"].get("tpr", {}).get("value"),
                "disc_tpr_at_fpr_le_1pct": d["fpr_le_0.01"].get("tpr", {}).get("value"),
            }
        )
    pd.DataFrame(rows).to_csv(OUT / "comparison.csv", index=False, float_format="%.6f")
    ek.dump_json(
        OUT / "metrics.json",
        {
            "crystal": crystal,
            "disc": disc,
            "hash_bits": HASH_BITS,
            "disc_seed": SEED,
            "nn_targets": NN_TARGETS,
        },
    )
    ek.dump_json(
        OUT / "run_meta.json",
        {
            "date": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "commit": er._cmd(["git", "rev-parse", "HEAD"], cwd=ROOT),
            "dirty_files": er._cmd(
                ["git", "status", "--porcelain"], cwd=ROOT
            ).splitlines(),
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "libraries": {
                n: metadata.version(n)
                for n in ("imagehash", "pillow", "numpy", "pandas", "PyWavelets")
            },
            "photos": len(photos),
            "disc_items": len(items),
        },
    )
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
