#!/usr/bin/env python3
"""Times the AI worker steps (InfoGain score and SSCD embedding) without Docker.

The script calls the same ``QualityScorer.score`` and ``SscdEmbedder.embed`` as
``services/ai_worker/main.py``, one image at a time, on the DISC2021 sample that
``eval_meta.ipynb`` draws with seed 7 (references, augmented queries and
distractors; exact copies are skipped because their bytes repeat references).
It measures the steps before the PostgreSQL transaction (``score_ms`` and
``embed_ms``); ``resolve_ms`` and the gateway stages need the Docker stack and
are measured by ``eval_meta.ipynb``.

Usage (from services/ai_worker)::

    uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/bench_ai.py
    # redraw W8 from results/bench_ai/ai_times.csv only:
    uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/bench_ai.py --plot-only
"""

from __future__ import annotations

import io
import statistics
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "ai_worker"))
sys.path.insert(0, str(ROOT / "scripts"))

import evalkit as ek  # noqa: E402
import evalplots as ep  # noqa: E402
import evalrun as er  # noqa: E402
import pandas as pd  # noqa: E402
import torch  # noqa: E402
from embeddings.sscd import get_embedder  # noqa: E402
from PIL import Image  # noqa: E402
from quality.score import get_scorer  # noqa: E402

SEED = 7
WARMUP = 5
OUT = ROOT / "results" / "bench_ai"
FIG_DIR = ROOT / "WUT-Thesis" / "tex" / "img" / "ch5"


def spearman(x: list[float], y: list[float]) -> float:
    """Spearman rank correlation (average ranks for ties)."""

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda i: values[i])
        out = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                out[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return out

    rx, ry = ranks(x), ranks(y)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    var = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return cov / var if var else float("nan")


def plot_only() -> None:
    """Redraws W8 from the saved ``ai_times.csv`` without timing anything again."""
    fig = ep.plot_ai_host_times(pd.read_csv(OUT / "ai_times.csv"))
    ep.save(fig, FIG_DIR, "w8-czas-ai-host")
    print(f"redrew w8-czas-ai-host from {OUT / 'ai_times.csv'}")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--plot-only" in sys.argv[1:]:
        plot_only()
        return
    OUT.mkdir(parents=True, exist_ok=True)
    paths = er.Paths(ROOT)
    sample = er.build_manifest(paths, ek.SampleConfig(seed=SEED))
    items = [i for i in sample.items if i.cohort != "exact_dup"]
    embedder = get_embedder()
    embedder.load()
    scorer = get_scorer()
    archives = {s: zipfile.ZipFile(paths.archive(s)) for s in ("refs", "queries")}
    rows = []
    try:
        for index, item in enumerate(items):
            data = archives[item.source].read(item.member)
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
            started = time.perf_counter()
            quality = scorer.score(io.BytesIO(data))
            score_ms = (time.perf_counter() - started) * 1000
            started = time.perf_counter()
            embedder.embed(io.BytesIO(data))
            embed_ms = (time.perf_counter() - started) * 1000
            if index < WARMUP:
                continue
            rows.append(
                {
                    "file": item.file_name,
                    "cohort": item.cohort,
                    "size_bytes": len(data),
                    "width": width,
                    "height": height,
                    "pixels": width * height,
                    "quality": quality.total,
                    "q_res": quality.resolution,
                    "q_sharp": quality.sharpness,
                    "q_con": quality.contrast,
                    "score_ms": score_ms,
                    "embed_ms": embed_ms,
                }
            )
    finally:
        for archive in archives.values():
            archive.close()
    frame = pd.DataFrame(rows)
    frame.to_csv(OUT / "ai_times.csv", index=False, float_format="%.4f")
    summary = {
        "images": len(frame),
        "warmup_skipped": WARMUP,
        "torch": torch.__version__,
        "torch_threads": torch.get_num_threads(),
        "score_ms": ek.describe(frame["score_ms"].tolist()),
        "embed_ms": ek.describe(frame["embed_ms"].tolist()),
        "total_ms": ek.describe((frame["score_ms"] + frame["embed_ms"]).tolist()),
        "size_bytes": ek.describe(frame["size_bytes"].tolist()),
        "pixels": ek.describe(frame["pixels"].tolist()),
        "spearman": {
            "score_ms_vs_pixels": spearman(
                frame["score_ms"].tolist(), frame["pixels"].tolist()
            ),
            "embed_ms_vs_pixels": spearman(
                frame["embed_ms"].tolist(), frame["pixels"].tolist()
            ),
            "q_sharp_vs_q_res": spearman(
                frame["q_sharp"].tolist(), frame["q_res"].tolist()
            ),
        },
        "embed_share_of_total": float(
            frame["embed_ms"].sum() / (frame["score_ms"] + frame["embed_ms"]).sum()
        ),
    }
    ek.dump_json(OUT / "summary.json", summary)
    meta = er.run_meta(
        paths, {"seed": SEED, "warmup": WARMUP, "mode": "sequential, host CPU"}
    )
    meta.pop("docker_compose_ps", None)
    meta.pop("docker_info", None)
    meta.pop("ai_worker_torch_and_weights_sha256", None)
    meta["torch"] = torch.__version__
    ek.dump_json(OUT / "run_meta.json", meta)

    fig = ep.plot_ai_host_times(pd.read_csv(OUT / "ai_times.csv"))
    ep.save(fig, FIG_DIR, "w8-czas-ai-host")
    print(
        {
            k: summary[k]
            for k in ("images", "torch_threads", "embed_share_of_total", "spearman")
        }
    )
    print("score_ms", summary["score_ms"])
    print("embed_ms", summary["embed_ms"])


if __name__ == "__main__":
    main()
