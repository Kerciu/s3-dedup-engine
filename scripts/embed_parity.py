#!/usr/bin/env python3
"""Compares SSCD vectors computed in two environments (X4).

The chapter-5 thresholds and timings were computed on the host, while the
gateway's verdicts come from the AI worker container. This script shows that
both produce the same vectors for the same files.

``pick`` lists a seeded sample of Near Duplicate images. ``dump`` embeds the
given files with the worker's own ``get_embedder()`` and writes the vectors
with the library versions. It needs only the worker code, so it also runs
inside the container. ``compare`` reports the largest absolute coordinate
difference and the smallest cosine similarity between two dumps.

Usage (from services/ai_worker)::

    uv run python ../../scripts/embed_parity.py pick > files.txt
    uv run python ../../scripts/embed_parity.py dump --out host.json --list files.txt
    docker compose -f ../../infra/docker/docker-compose.yml exec ai_worker \\
        python /tmp/embed_parity.py dump --out /tmp/container.json /tmp/x4/*.jpg
    uv run python ../../scripts/embed_parity.py compare host.json container.json \\
        --out ../../results/x4_embed_parity/host_vs_container.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "services" / "ai_worker"
CRYSTAL = ROOT / ".datasets" / "crystal0801-near-duplicate-dataset"
SEED = 7
SAMPLE = 20
TOLERANCE = 1e-5


def pick(root: Path, n: int, seed: int) -> list[Path]:
    """Seeded sample of image files under root (sorted first, so it is stable)."""
    files = sorted(
        p for p in root.rglob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )
    return sorted(random.Random(seed).sample(files, min(n, len(files))))


def dump(paths: list[Path], out: Path) -> None:
    if WORKER.is_dir():
        sys.path.insert(0, str(WORKER))
    else:  # inside the container: run from /app
        sys.path.insert(0, str(Path.cwd()))
    import numpy as np
    import PIL
    import torch
    from embeddings.sscd import get_embedder

    embedder = get_embedder()
    vectors = []
    for path in paths:
        with path.open("rb") as fh:
            vectors.append(embedder.embed(fh))
    payload = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "torch": torch.__version__,
        "torch_threads": torch.get_num_threads(),
        "numpy": np.__version__,
        "pillow": PIL.__version__,
        "files": [p.name for p in paths],
        "file_sha256": [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths],
        "vectors": vectors,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload) + "\n", encoding="utf-8")
    print(f"wrote {len(vectors)} vectors to {out}")


def compare(a: dict, b: dict) -> dict:
    """Largest |a_i - b_i| and smallest cosine similarity per matching file.

    Vectors are matched by file name (paths differ between host and
    container), and each pair must have the same SHA-256.
    """
    rows_a = {n: (h, v) for n, h, v in zip(a["files"], a["file_sha256"], a["vectors"])}
    rows_b = {n: (h, v) for n, h, v in zip(b["files"], b["file_sha256"], b["vectors"])}
    if set(rows_a) != set(rows_b):
        raise SystemExit("the two dumps cover different file names")
    if any(rows_a[n][0] != rows_b[n][0] for n in rows_a):
        raise SystemExit("a file name has different bytes in the two dumps")
    per_file = []
    for name in sorted(rows_a):
        va, vb = rows_a[name][1], rows_b[name][1]
        diff = max(abs(x - y) for x, y in zip(va, vb))
        dot = sum(x * y for x, y in zip(va, vb))
        norm = math.sqrt(sum(x * x for x in va)) * math.sqrt(sum(y * y for y in vb))
        per_file.append(
            {"file": name, "max_abs_diff": diff, "cosine_similarity": dot / norm}
        )
    max_diff = max(r["max_abs_diff"] for r in per_file)
    keys = ("platform", "python", "torch", "torch_threads", "numpy", "pillow")
    return {
        "n_images": len(per_file),
        "max_abs_diff": max_diff,
        "min_cosine_similarity": min(r["cosine_similarity"] for r in per_file),
        "max_cosine_distance": max(1 - r["cosine_similarity"] for r in per_file),
        "tolerance": TOLERANCE,
        "within_tolerance": max_diff < TOLERANCE,
        "a": {k: a[k] for k in keys},
        "b": {k: b[k] for k in keys},
        "per_file": per_file,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pick", help="print a seeded sample of image paths")
    p.add_argument("--root", type=Path, default=CRYSTAL)
    p.add_argument("-n", type=int, default=SAMPLE)
    p.add_argument("--seed", type=int, default=SEED)
    d = sub.add_parser("dump", help="embed files and write the vectors")
    d.add_argument("--out", type=Path, required=True)
    d.add_argument("--list", type=Path, help="file with one image path per line")
    d.add_argument("paths", type=Path, nargs="*")
    c = sub.add_parser("compare", help="compare two dumps")
    c.add_argument("a", type=Path)
    c.add_argument("b", type=Path)
    c.add_argument("--out", type=Path)
    args = ap.parse_args()

    if args.cmd == "pick":
        for path in pick(args.root, args.n, args.seed):
            print(path.as_posix())
    elif args.cmd == "dump":
        paths = list(args.paths)
        if args.list:
            lines = args.list.read_text(encoding="utf-8").splitlines()
            paths += [Path(line.strip()) for line in lines if line.strip()]
        if not paths:
            ap.error("dump needs image paths or --list")
        dump(sorted(paths), args.out)
    else:
        result = compare(
            json.loads(args.a.read_text(encoding="utf-8")),
            json.loads(args.b.read_text(encoding="utf-8")),
        )
        text = json.dumps(result, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text + "\n", encoding="utf-8")
        summary = {
            k: result[k] for k in ("n_images", "max_abs_diff", "within_tolerance")
        }
        print(json.dumps(summary))


if __name__ == "__main__":
    main()
