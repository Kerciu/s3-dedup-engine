#!/usr/bin/env python3
"""Sentence statistics of the thesis chapters (work plan, section 11).

Procedure: remove comments, the environments ``lstlisting``, ``equation``,
``align``, ``table`` and ``figure`` and display math ``$$...$$`` / ``\\[...\\]``;
drop ``\\cite``, ``\\ref``, ``\\eqref`` and ``\\label``; keep the text of other
commands; replace inline math by one token; split into sentences after ``.?!``
followed by whitespace and an upper-case letter; count words.

Reported per file: number of sentences, mean length in words, share of
sentences with at most 10 words, and the number of the constructions
"..., a nie ...", "Nie jest to"/"nie oznacza" and "Jest to".

Usage::

    python -I scripts/style_stats.py WUT-Thesis/tex/3-architecture.tex WUT-Thesis/tex/4-ai-module.tex
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ENVIRONMENTS = (
    "lstlisting",
    "equation",
    "equation*",
    "align",
    "align*",
    "table",
    "figure",
    "tikzpicture",
)
UPPER = "A-ZĄĆĘŁŃÓŚŹŻ"


def _drop(match: re.Match) -> str:
    """Removes an environment; a display ending with a full stop ends the sentence."""
    body = re.sub(r"\\label\{[^}]*\}|\s", "", match.group(0))
    body = re.sub(r"\\end\{[^}]*\}$", "", body)
    return " . " if body.endswith(".") else " "


def clean(text: str) -> str:
    text = re.sub(r"(?<!\\)%.*", "", text)
    for env in ENVIRONMENTS:
        text = re.sub(
            r"\\begin\{" + re.escape(env) + r"\}.*?\\end\{" + re.escape(env) + r"\}",
            _drop,
            text,
            flags=re.S,
        )
    text = re.sub(r"\$\$.*?\$\$", " ", text, flags=re.S)
    text = re.sub(r"\\\[.*?\\\]", " ", text, flags=re.S)
    text = re.sub(r"\\input\{[^}]*\}", " ", text)
    text = re.sub(r"~?\\(?:cite|ref|eqref|label|autoref)\{[^}]*\}", "", text)
    text = re.sub(r"\\\((.*?)\\\)", " X ", text, flags=re.S)
    text = re.sub(r"\$[^$]*\$", " X ", text)
    text = re.sub(r"\\(?:sub)*section\*?\{[^}]*\}", " ", text)
    text = re.sub(r"\\paragraph\{([^}]*)\}", r"\1. ", text)
    text = re.sub(r"\\item\b", " ", text)
    text = re.sub(r"\\begin\{[^}]*\}(\[[^\]]*\])?|\\end\{[^}]*\}", " ", text)
    for _ in range(3):
        text = re.sub(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\[a-zA-Z@]+\*?", " ", text)
    text = text.replace("{", "").replace("}", "").replace("~", " ").replace("\\", " ")
    return re.sub(r"\s+", " ", text).strip()


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s\.\s(?=\S)", ". ", text)
    parts = re.split(rf"(?<=[.?!])\s+(?=[{UPPER}„])", text)
    return [p.strip() for p in parts if len(re.findall(r"\w+", p)) > 0]


def stats(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    text = clean(raw)
    sents = sentences(text)
    lengths = [
        len(re.findall(r"[\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ][\w\-ąćęłńóśźżĄĆĘŁŃÓŚŹŻ,.]*", s))
        for s in sents
    ]
    lengths = [n for n in lengths if n > 0]
    plain = re.sub(r"(?<!\\)%.*", "", raw)
    return {
        "file": path.name,
        "sentences": len(lengths),
        "mean_words": sum(lengths) / len(lengths) if lengths else 0.0,
        "share_le_10": sum(1 for n in lengths if n <= 10) / len(lengths)
        if lengths
        else 0.0,
        "a_nie": len(re.findall(r",\s+a\s+nie\b", plain)),
        "nie_jest_to": len(re.findall(r"\b[Nn]ie jest to\b|\bnie oznacza\b", plain)),
        "jest_to": len(re.findall(r"\bJest to\b", plain)),
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    paths = [Path(p) for p in sys.argv[1:]] or sorted(
        (Path(__file__).resolve().parents[1] / "WUT-Thesis" / "tex").glob("[2-6]-*.tex")
    )
    print(
        f"{'plik':<32}{'zdań':>6}{'śr. słów':>10}{'≤10 słów':>10}{', a nie':>9}{'nie jest to':>13}{'Jest to':>9}"
    )
    for path in paths:
        s = stats(path)
        print(
            f"{s['file']:<32}{s['sentences']:>6}{s['mean_words']:>10.1f}{s['share_le_10']:>10.0%}"
            f"{s['a_nie']:>9}{s['nie_jest_to']:>13}{s['jest_to']:>9}"
        )


if __name__ == "__main__":
    main()
