"""Quality-factor analysis of DISC2021 substitutions in the phased evaluation (R3.2).

In the phased order (references, binary copies, queries) every ``replaced``
outcome of an ``augmented`` query means that a transformed copy replaced its
original reference. The script recomputes the three quality factors of the
query and of the reference with the AI Worker's own scorer and summarises
which factor decided the outcome, separately for replaced and rejected pairs.

Run from ``services/ai_worker``::

    uv run --with-requirements ../../scripts/requirements-tune.txt \
        python ../../scripts/analyze_substitutions.py --datasets <.datasets/meta>

Writes ``results/eval_meta/A/tables/substitutions_quality.csv`` and
``substitutions_summary.json``.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import zipfile
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "ai_worker"))

from quality.score import get_scorer  # noqa: E402

RUNS = ROOT / "results" / "eval_meta" / "A"
OUT = RUNS / "tables"


def zip_index(folder: Path) -> tuple[zipfile.ZipFile, dict[str, str]]:
    archive = zipfile.ZipFile(next(folder.glob("*.zip")))
    names = {Path(n).name: n for n in archive.namelist() if n.endswith(".jpg")}
    return archive, names


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--datasets", type=Path, required=True)
    args = parser.parse_args()
    refs, ref_names = zip_index(args.datasets / "refs_50k_0")
    queries, query_names = zip_index(args.datasets / "dev_queries_50k_0")
    scorer = get_scorer()

    def score(name: str):
        archive, names = (
            (refs, ref_names) if name.startswith("R") else (queries, query_names)
        )
        return scorer.score(io.BytesIO(archive.read(names[name])))

    rows, summary = [], {}
    for run in sorted(
        p
        for p in RUNS.iterdir()
        if p.name.startswith("2026") and "repeat" not in p.name
    ):
        seed = run.name.rsplit("_s", 1)[1]
        events = list(
            csv.DictReader(open(run / "events_labeled.csv", encoding="utf-8"))
        )
        matched = [
            e
            for e in events
            if e["cohort"] == "augmented"
            and e["label"] in ("TP_dedup", "TP_substitute")
        ]
        stats = {"matched": len(matched), "replaced": 0, "rejected": 0}
        factors = {"replaced": [], "rejected": []}
        for e in matched:
            kind = "replaced" if e["outcome"] == "replaced" else "rejected"
            stats[kind] += 1
            q, r = score(e["file"]), score(e["existing_image_key"])
            d = {
                "res": q.resolution - r.resolution,
                "sharp": q.sharpness - r.sharpness,
                "con": q.contrast - r.contrast,
            }
            weighted = {
                "res": 0.5 * d["res"],
                "sharp": 0.3 * d["sharp"],
                "con": 0.2 * d["con"],
            }
            top = max(weighted, key=lambda k: abs(weighted[k]))
            factors[kind].append((d, weighted, top))
            rows.append(
                {
                    "seed": seed,
                    "query": e["file"],
                    "reference": e["existing_image_key"],
                    "outcome": kind,
                    "q_res_query": round(q.resolution, 6),
                    "q_res_ref": round(r.resolution, 6),
                    "q_sharp_query": round(q.sharpness, 6),
                    "q_sharp_ref": round(r.sharpness, 6),
                    "q_con_query": round(q.contrast, 6),
                    "q_con_ref": round(r.contrast, 6),
                    "Q_query": round(q.total, 6),
                    "Q_ref": round(r.total, 6),
                    "dominant_factor": top,
                }
            )
        for kind, items in factors.items():
            if not items:
                continue
            stats[kind + "_query_sharper"] = sum(d["sharp"] > 0 for d, _, _ in items)
            stats[kind + "_query_more_pixels"] = sum(d["res"] > 0 for d, _, _ in items)
            stats[kind + "_query_more_contrast"] = sum(
                d["con"] > 0 for d, _, _ in items
            )
            stats[kind + "_dominant"] = {
                k: sum(t == k for _, _, t in items) for k in ("res", "sharp", "con")
            }
            stats[kind + "_median_weighted_delta"] = {
                k: round(median(w[k] for _, w, _ in items), 4)
                for k in ("res", "sharp", "con")
            }
        stats["share_copy_kept"] = round(stats["replaced"] / stats["matched"], 4)
        summary[f"seed_{seed}"] = stats

    OUT.mkdir(parents=True, exist_ok=True)
    with open(
        OUT / "substitutions_quality.csv", "w", newline="", encoding="utf-8"
    ) as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (OUT / "substitutions_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
