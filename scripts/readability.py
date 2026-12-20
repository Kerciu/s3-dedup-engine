#!/usr/bin/env python3
"""Readability statistics per chapter (review fixes, task 4.0).

Uses the cleaning and sentence splitting of ``style_stats.py``. Paragraphs
are blocks separated by blank lines in the source, after removing floats,
listings and display math; blocks without a sentence are skipped. Reports
the mean sentence length in words, the shares of sentences longer than 30
and 40 words, the mean number of sentences per paragraph and the number of
"X, a nie Y" / ", nie " constructions.

Usage::

    python -I scripts/readability.py [--root WUT-Thesis] [--abstracts]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from style_stats import ENVIRONMENTS, clean, sentences  # noqa: E402

CHAPTERS = [
    ("R1 Wstęp", "tex/1-wstep.tex"),
    ("R2 Technologie", "tex/2-tech-stack-overview.tex"),
    ("R3 Architektura", "tex/3-architecture.tex"),
    ("R4 AI Worker", "tex/4-ai-module.tex"),
    ("R5 AWS", "tex/5-aws.tex"),
    ("R6 Ewaluacja", "tex/5-experiments-finops.tex"),
    ("R7 Podsumowanie", "tex/6-podsumowanie.tex"),
]


def strip_floats(text: str) -> str:
    text = "\n".join(re.sub(r"(?<!\\)%.*", "", ln) for ln in text.splitlines())
    for env in ENVIRONMENTS + ("itemize",):
        e = re.escape(env)
        if env == "itemize":
            continue
        text = re.sub(rf"\\begin\{{{e}\}}.*?\\end\{{{e}\}}", "\n\n", text, flags=re.S)
    return text


def chapter_stats(text: str) -> dict:
    body = strip_floats(text)
    paras = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
    counts, lengths = [], []
    for p in paras:
        ss = sentences(clean(p))
        ss = [s for s in ss if len(re.findall(r"\w+", s)) >= 3]
        if not ss:
            continue
        counts.append(len(ss))
        lengths += [len(re.findall(r"\w+", s)) for s in ss]
    n = len(lengths)
    plain = clean(body)
    return {
        "sentences": n,
        "mean": sum(lengths) / n if n else 0.0,
        "gt30": sum(x > 30 for x in lengths) / n if n else 0.0,
        "gt40": sum(x > 40 for x in lengths) / n if n else 0.0,
        "per_para": sum(counts) / len(counts) if counts else 0.0,
        "a_nie": len(re.findall(r",\s+a\s+nie\s", plain)),
        "nie": len(re.findall(r",\s+nie\s", plain)),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--root", type=Path, default=Path(__file__).resolve().parents[1] / "WUT-Thesis"
    )
    args = parser.parse_args()
    rows = [
        (name, chapter_stats((args.root / f).read_text(encoding="utf-8")))
        for name, f in CHAPTERS
    ]
    main_tex = (args.root / "main.tex").read_text(encoding="utf-8")
    pl = main_tex[main_tex.index(r"\abstract") : main_tex.index(r"\keywords")]
    en = main_tex[
        main_tex.index(r"\secondabstract") : main_tex.index(r"\secondkeywords")
    ]
    for name, part in (("Streszczenie PL", pl), ("Streszczenie EN", en)):
        st = chapter_stats(part.split("\n", 1)[1])
        st["words"] = len(re.findall(r"\w+", clean(part.split("\n", 1)[1])))
        rows.append((name, st))
    print(
        "| Część | zdań | śr. słów | >30 słów | >40 słów | zdań/akapit | „, a nie” | „, nie” |"
    )
    print("|---|---|---|---|---|---|---|---|")
    for name, s in rows:
        extra = f" ({s['words']} słów)" if "words" in s else ""
        print(
            f"| {name}{extra} | {s['sentences']} | {s['mean']:.1f} | {s['gt30']:.0%} | {s['gt40']:.0%} "
            f"| {s['per_para']:.1f} | {s['a_nie']} | {s['nie']} |"
        )


if __name__ == "__main__":
    main()
