#!/usr/bin/env python3
"""Draws figures that need no measurement data (R7: InfoGain trade-off).

Usage (from the repository root, in the notebook environment)::

    uv run --project services/ai_worker --with-requirements scripts/requirements-tune.txt \
        python scripts/make_static_figures.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evalplots as ep  # noqa: E402


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    out = root / "WUT-Thesis" / "tex" / "img" / "ch4"
    fig = ep.plot_infogain_region()
    for path in ep.save(fig, out, "infogain-obszar"):
        print(path)


if __name__ == "__main__":
    main()
