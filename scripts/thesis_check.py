#!/usr/bin/env python3
"""Consistency checks of the thesis sources (definition of done, section 12.1).

* lists every ``\\label`` and every ``\\cite`` key in ``WUT-Thesis/main.tex`` and
  ``WUT-Thesis/tex/*.tex`` and compares them with a saved snapshot,
* reports labels without any ``\\ref``/``\\eqref`` and figures or tables
  without a label,
* greps for forbidden phrases (template leftovers, wrong model names, ``--`` in
  ``\\texttt``),
* summarises a LaTeX log: undefined references and overfull boxes above 5 pt.

Usage::

    python -I scripts/thesis_check.py --snapshot before.json      # save state
    python -I scripts/thesis_check.py --compare before.json [--log build/main.log]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "WUT-Thesis"
FORBIDDEN = [
    "lipsum",
    "kant",
    "Lorem",
    "WEIRD",
    "BRISQUE",
    "CLIP",
    "ViT",
    "cosinus",
    r"\texttt{--",
    "O(1)",
]
LABEL = re.compile(r"\\label\{([^}]*)\}")
REF = re.compile(r"\\(?:eq|auto|page|c|C)?ref\{([^}]*)\}")
CITE = re.compile(
    r"\\(?:cite|textcite|parencite|autocite)\*?(?:\[[^\]]*\])*\{([^}]*)\}"
)
FLOAT = re.compile(r"\\begin\{(figure|table)\}(.*?)\\end\{\1\}", re.S)


def sources() -> list[Path]:
    files = [ROOT / "main.tex"]
    files += sorted((ROOT / "tex").rglob("*.tex"))
    return [f for f in files if f.name != "3-code-listings.tex"]


def strip_comments(text: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", text)


def collect() -> dict:
    labels: dict[str, str] = {}
    refs: set[str] = set()
    cites: set[str] = set()
    unlabeled: list[str] = []
    forbidden: list[str] = []
    for path in sources():
        raw = path.read_text(encoding="utf-8")
        text = strip_comments(raw)
        rel = path.relative_to(ROOT).as_posix()
        for match in LABEL.finditer(text):
            labels[match.group(1)] = rel
        for match in REF.finditer(text):
            refs.update(k.strip() for k in match.group(1).split(","))
        for match in CITE.finditer(text):
            cites.update(k.strip() for k in match.group(1).split(","))
        for match in FLOAT.finditer(text):
            if "\\label" not in match.group(2):
                line = text[: match.start()].count("\n") + 1
                unlabeled.append(f"{rel}:{line} {match.group(1)}")
        for word in FORBIDDEN:
            for number, line in enumerate(text.splitlines(), start=1):
                if word in line:
                    forbidden.append(f"{rel}:{number}: {word}")
    return {
        "labels": labels,
        "refs": sorted(refs),
        "cites": sorted(cites),
        "unreferenced_labels": sorted(
            k
            for k in labels
            if k not in refs
            and not k.startswith(("chap:", "sec:", "subsec:", "subsubsec:"))
        ),
        "unlabeled_floats": unlabeled,
        "forbidden": forbidden,
    }


def log_summary(log_path: Path) -> dict:
    text = log_path.read_text(encoding="latin-1")
    undefined = sorted(
        set(
            re.findall(
                r"LaTeX Warning: (?:Reference|Citation) [`']([^']*)' on page", text
            )
        )
    )
    overfull = [
        (float(pt), line)
        for pt, line in re.findall(
            r"Overfull \\hbox \(([\d.]+)pt too wide\) in paragraph at lines (\d+--\d+)",
            text,
        )
    ]
    return {
        "undefined": undefined,
        "overfull_over_5pt": [
            f"{pt:.1f}pt lines {ln}" for pt, ln in overfull if pt > 5
        ],
        "overfull_total": len(overfull),
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, help="write the current state to JSON")
    parser.add_argument("--compare", type=Path, help="compare with a saved snapshot")
    parser.add_argument("--log", type=Path, help="LaTeX log to summarise")
    args = parser.parse_args()
    state = collect()
    status = 0
    if args.snapshot:
        args.snapshot.write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(
            f"saved {len(state['labels'])} labels and {len(state['cites'])} cite keys"
        )
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        lost_labels = sorted(set(before["labels"]) - set(state["labels"]))
        lost_cites = sorted(set(before["cites"]) - set(state["cites"]))
        print("labels removed:", lost_labels or "none")
        print("cite keys removed:", lost_cites or "none")
        print("labels added:", sorted(set(state["labels"]) - set(before["labels"])))
        print("cite keys added:", sorted(set(state["cites"]) - set(before["cites"])))
        status |= bool(lost_labels or lost_cites)
    print("forbidden phrases:", state["forbidden"] or "none")
    print("floats without label:", state["unlabeled_floats"] or "none")
    print(
        "labels never referenced (fig/tab/eq/lst):",
        state["unreferenced_labels"] or "none",
    )
    if args.log:
        summary = log_summary(args.log)
        print("undefined references/citations:", summary["undefined"] or "none")
        print(
            f"overfull boxes: {summary['overfull_total']}, above 5 pt:",
            summary["overfull_over_5pt"] or "none",
        )
    return status


if __name__ == "__main__":
    raise SystemExit(main())
