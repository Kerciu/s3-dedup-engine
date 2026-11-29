#!/usr/bin/env python3
"""Figures W5-W10 and their tables, drawn only from saved eval_meta results.

``eval_meta.ipynb`` calls :func:`draw` after its runs; the script also redraws
the figures from results already on disk, e.g. when mode A finished but mode B
has not been run yet (W9 is then skipped).

Usage (from services/ai_worker)::

    uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/eval_figures.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import evalkit as ek  # noqa: E402
import evalplots as ep  # noqa: E402
import pandas as pd  # noqa: E402

RESULTS = ROOT / "results" / "eval_meta"
FIG_DIR = ROOT / "WUT-Thesis" / "tex" / "img" / "ch5"


def latest_a_dirs(results: Path = RESULTS) -> list[Path]:
    """The newest mode-A run per seed (directories ``<ts>_s<seed>``)."""
    by_seed: dict[str, Path] = {}
    for d in sorted((results / "A").glob("*_s*")):
        if d.is_dir() and not d.name.endswith("_repeat"):
            by_seed[d.name.rsplit("_s", 1)[1]] = d
    return [by_seed[s] for s in sorted(by_seed, key=int)]


def latest_b_dir(results: Path = RESULTS) -> Path | None:
    """The newest mode-B series that has its ``throughput.csv``."""
    done = [
        d for d in sorted((results / "B").glob("*")) if (d / "throughput.csv").is_file()
    ]
    return done[-1] if done else None


def draw(
    a_dirs: list[Path],
    b_dir: Path | None,
    fig_dir: Path = FIG_DIR,
    tables_dir: Path | None = None,
    show: bool = False,
) -> dict[str, object]:
    """Saves W5-W8 and W10 from mode A and W9 from mode B (if given)."""
    if not a_dirs:
        raise SystemExit("no mode-A results")
    events_a = pd.concat(
        [pd.read_csv(d / "events_labeled.csv").assign(run=d.name) for d in a_dirs],
        ignore_index=True,
    )
    first_a = pd.read_csv(a_dirs[0] / "events_labeled.csv")
    figures = {
        "w5-macierz-etykiet": ep.plot_label_matrix(first_a),
        "w6-lejek-etapow": ep.plot_funnel(first_a),
        "w7-czasy-etapow": ep.plot_stage_box(events_a),
        "w8-czas-ai-workera": ep.plot_ai_times(events_a),
        "w10-czas-od-rozmiaru": ep.plot_size_vs_time(events_a),
    }
    if b_dir is not None:
        figures["w9-przepustowosc"] = ep.plot_throughput(
            pd.read_csv(b_dir / "throughput.csv")
        )
    for name, fig in figures.items():
        ep.save(fig, fig_dir, name)
        if show:
            ep.show(fig)

    tables_dir = tables_dir or a_dirs[0].parent / "tables"
    tables_dir.mkdir(parents=True, exist_ok=True)
    ep.label_table(first_a).to_csv(tables_dir / f"label_matrix_{a_dirs[0].name}.csv")
    ep.funnel_table(first_a).to_csv(
        tables_dir / f"funnel_{a_dirs[0].name}.csv", index=False
    )
    ep.stage_stats(events_a).to_csv(tables_dir / "stage_times_all_seeds.csv")
    events_a[list(ek.AI_TIMINGS)].describe(percentiles=[0.5, 0.95]).to_csv(
        tables_dir / "ai_times_all_seeds.csv"
    )
    rows = []
    for d in a_dirs:
        r = json.loads((d / "summary.json").read_text(encoding="utf-8"))["rates"]
        rows.append(
            {
                "run": d.name,
                "tpr": r["tpr"]["value"],
                "tpr_low": r["tpr"]["ci_low"],
                "tpr_high": r["tpr"]["ci_high"],
                "fpr": r["fpr"]["value"],
                "fpr_low": r["fpr"]["ci_low"],
                "fpr_high": r["fpr"]["ci_high"],
                "precision": r["precision"]["value"],
            }
        )
    pd.DataFrame(rows).to_csv(tables_dir / "rates_per_seed.csv", index=False)
    return {
        "figures": sorted(figures),
        "a_dirs": [d.name for d in a_dirs],
        "b_dir": b_dir.name if b_dir else None,
        "label_table": ep.label_table(first_a),
        "stage_stats": ep.stage_stats(events_a),
    }


def main() -> None:
    a_dirs, b_dir = latest_a_dirs(), latest_b_dir()
    out = draw(a_dirs, b_dir)
    print("figures:", out["figures"])
    print("mode A:", out["a_dirs"], "| mode B:", out["b_dir"] or "none (W9 skipped)")
    print(out["label_table"])
    print(out["stage_stats"])


if __name__ == "__main__":
    main()
