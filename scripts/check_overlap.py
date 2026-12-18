"""Reports shared word sequences between a new LaTeX text and reference texts.

Usage:
    python -I scripts/check_overlap.py NEW.tex [NEW2.tex ...] --ref PATH [--ref PATH ...]
        [--min-words 8] [--json OUT]

Without ``--ref`` the references are the working report
``docs/thesis-notes/Architektura deduplikacji obrazów w AWS.md`` and every
``WUT-Thesis/tex/*.tex`` that is not listed as NEW. A ``--ref`` that is a
directory contributes every ``*.tex`` and ``*.md`` file in it. Exit code 1
means at least one overlap was found, 0 means none.

Pipeline for every file:

1. ``strip_latex`` (``.tex``) or ``strip_markdown`` (``.md``) removes markup.
   Line breaks are preserved so token line numbers stay valid. Dropped
   completely: comments, ``equation``/``align``/``tikzpicture``/``lstlisting``/
   ``verbatim`` environments and other math, ``\\cite``, ``\\ref``, ``\\label``,
   ``\\url``, ``\\texttt``, ``\\includegraphics`` and ``tabular`` column specs.
   Formatting commands (``\\textit``, ``\\emph``, ``\\section``, ``\\caption``,
   ...) keep their text argument. Markdown code spans are removed and links keep
   their text.
2. ``tokens`` lowercases and splits on everything but Unicode letters and
   digits (Polish diacritics are kept).

Excluded tokens (proper names, API names, paths do not count):

* Tokens containing digits are dropped by ``tokens``.
* Identifiers are masked in place in the stripped text: words joined by
  ``_``, ``/`` or ``.`` (``ai_worker``, ``incoming/``, ``boto3.client``) and
  camelCase or PascalCase words with an inner capital (``PutObject``,
  ``DynamoDB``).
* ``identifier_stopset`` collects, from the ORIGINAL text, every identifier of
  that kind and every backtick or ``\\texttt`` code span. A single-token
  identifier (``dynamodb``) goes into a stop-set that is dropped from both the
  new text and the references. Multi-token code spans (``gateway-fn``) are only
  removed in place, so common prose words such as ``gateway`` are not erased
  globally by them.

Matching (``find_overlaps``): n-gram shingles (n = ``--min-words``) of the
reference are hashed into a dict. Consecutive matching shingles that follow
the same diagonal in the reference merge into one maximal run, reported once
with its length in words and the line of its first word in the new file.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_NOTES = (
    ROOT / "docs" / "thesis-notes" / "Architektura deduplikacji obrazów w AWS.md"
)
DEFAULT_TEX_DIR = ROOT / "WUT-Thesis" / "tex"

# One level of nested braces is enough for the arguments removed below.
_ARG = r"\{(?:[^{}]|\{[^{}]*\})*\}"
_DROP_ENVS = (
    "equation|align|alignat|gather|multline|eqnarray|displaymath|math|flalign"
    "|tikzpicture|tikzcd|lstlisting|verbatim|minted|algorithmic|algorithm"
)


def _blank(match: re.Match[str]) -> str:
    """Replaces a removed span by as many newlines as it contained."""
    return "\n" * match.group(0).count("\n")


# --- LaTeX stripping ---------------------------------------------------------

_RE_COMMENT = re.compile(r"(?<!\\)%[^\n]*")
_RE_DROP_ENV = re.compile(
    rf"\\begin\{{(?P<n>(?:{_DROP_ENVS})\*?)\}}.*?\\end\{{(?P=n)\}}", re.DOTALL
)
_RE_DISPLAY_MATH = re.compile(r"\\\[.*?\\\]|\$\$.*?\$\$|\\\(.*?\\\)", re.DOTALL)
_RE_INLINE_MATH = re.compile(r"(?<!\\)\$[^$]*?(?<!\\)\$", re.DOTALL)
_RE_TABULAR = re.compile(
    rf"(\\begin\{{(?:tabular\*?|tabularx|longtable|tabulary|array)\}})(?:\[[^\]]*\])?(?:{_ARG}){{1,2}}"
)
_RE_VERB = re.compile(
    r"\\(?:verb|lstinline)\*?(?:\[[^\]]*\])?(?P<d>[^a-zA-Z\s{])(.*?)(?P=d)"
)
_RE_DROP_CMD = re.compile(
    r"\\(?:cite[a-zA-Z]*|ref|eqref|autoref|cref|Cref|pageref|nameref|label|url|nolinkurl"
    r"|texttt|includegraphics|input|include|vspace|hspace|bibliography|bibliographystyle"
    r"|usepackage|lstinputlisting)\*?(?:\[[^\]]*\])*" + _ARG
)
_RE_HREF = re.compile(r"\\href\{[^{}]*\}")
_RE_BEGIN_END = re.compile(r"\\(?:begin|end)\{[^{}]*\}(?:\[[^\]]*\])?")
_RE_ESCAPED_SYMBOL = re.compile(r"\\([%&$#_{}])")
_RE_CMD = re.compile(r"\\[a-zA-Z]+\*?")
_RE_SYMBOL_CMD = re.compile(r"\\[^a-zA-Z\s]")


def strip_latex(text: str) -> str:
    """Returns the prose of a LaTeX source with commands and code removed.

    Newlines of removed spans are kept so line numbers stay stable.
    """
    text = _RE_COMMENT.sub("", text)
    text = _RE_DROP_ENV.sub(_blank, text)
    text = _RE_DISPLAY_MATH.sub(_blank, text)
    text = _RE_INLINE_MATH.sub(_blank, text)
    text = _RE_TABULAR.sub(lambda m: m.group(1) + "\n" * m.group(0).count("\n"), text)
    text = _RE_VERB.sub(_blank, text)
    text = _RE_DROP_CMD.sub(_blank, text)
    text = _RE_HREF.sub("", text)
    text = _RE_BEGIN_END.sub(_blank, text)
    text = _RE_ESCAPED_SYMBOL.sub(
        lambda m: " " if m.group(1) in "{}" else m.group(1), text
    )
    text = text.replace("\\\\", " ").replace("~", " ")
    text = _RE_CMD.sub(" ", text)
    text = _RE_SYMBOL_CMD.sub(" ", text)
    return text.replace("{", " ").replace("}", " ")


# --- Markdown stripping ------------------------------------------------------

_RE_MD_FENCE = re.compile(r"^```.*?^```[^\n]*$", re.DOTALL | re.MULTILINE)
_RE_MD_CODE = re.compile(r"`[^`\n]*`")
_RE_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)\s]*(?:\s+\"[^\"]*\")?\)")
_RE_MD_URL = re.compile(r"https?://\S+")
_RE_MD_HTML = re.compile(r"<[^>\n]*>")


def strip_markdown(text: str) -> str:
    """Returns the prose of a Markdown file: code removed, links keep their text."""
    text = _RE_MD_FENCE.sub(_blank, text)
    text = _RE_MD_CODE.sub("", text)
    text = _RE_MD_LINK.sub(r"\1", text)
    text = _RE_MD_URL.sub("", text)
    return _RE_MD_HTML.sub("", text)


# --- Tokenisation and identifiers --------------------------------------------

_RE_WORD = re.compile(r"[^\W_]+")
_RE_PATHLIKE = re.compile(r"\w+(?:[_/.]\w+)+")
_RE_CAMEL = re.compile(
    r"\b(?:[a-ząćęłńóśźż0-9]+[A-ZĄĆĘŁŃÓŚŹŻ]\w*|[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż0-9]+[A-ZĄĆĘŁŃÓŚŹŻ]\w*)"
)
_RE_TEXTTT = re.compile(r"\\texttt\*?" + _ARG)
_RE_BACKTICK = re.compile(r"`([^`\n]+)`")


def tokens(text: str) -> list[str]:
    """Lowercase tokens of letters and digits, without tokens that contain digits."""
    return [
        t for t in _RE_WORD.findall(text.lower()) if not any(c.isdigit() for c in t)
    ]


def _is_identifier(word: str) -> bool:
    return bool(_RE_PATHLIKE.fullmatch(word) or _RE_CAMEL.fullmatch(word))


def mask_identifiers(text: str) -> str:
    """Replaces path-like and camelCase identifiers with a space."""
    text = _RE_PATHLIKE.sub(" ", text)
    return _RE_CAMEL.sub(" ", text)


def identifier_stopset(raw: str) -> set[str]:
    """Single-token names found as code spans or identifiers in the original text.

    ``raw`` is the unstripped LaTeX or Markdown source.
    """
    spans: list[str] = [m.group(1) for m in _RE_BACKTICK.finditer(raw)]
    spans += [
        m.group(0)[len("\\texttt") :].lstrip("*")[1:-1]
        for m in _RE_TEXTTT.finditer(raw)
    ]
    plain = _RE_BACKTICK.sub(" ", raw)
    plain = _RE_TEXTTT.sub(" ", plain).replace("\\_", "_")
    plain = _RE_CMD.sub(" ", plain)
    plain = _RE_MD_URL.sub(" ", plain)
    for pattern in (_RE_PATHLIKE, _RE_CAMEL):
        spans += [m.group(0) for m in pattern.finditer(plain)]
    stop: set[str] = set()
    for span in spans:
        found = tokens(span.replace("\\_", "_"))
        if len(found) == 1:
            stop.add(found[0])
    return stop


def tokens_with_lines(text: str) -> tuple[list[str], list[int]]:
    """Tokens of ``text`` and the 1-based line number of each one."""
    out: list[str] = []
    lines: list[int] = []
    for number, line in enumerate(text.splitlines(), start=1):
        for tok in tokens(line):
            out.append(tok)
            lines.append(number)
    return out, lines


# --- Matching ----------------------------------------------------------------


@dataclass(frozen=True)
class Overlap:
    """A maximal run of words shared by the new text and a reference."""

    start: int  # index of the first word in the new token list
    ref_start: int  # index of the first word in the reference token list
    length: int  # number of words in the run
    text: str


def find_overlaps(
    new_tokens: Sequence[str], ref_tokens: Sequence[str], n: int
) -> list[Overlap]:
    """Maximal runs of at least ``n`` consecutive words present in both lists.

    Consecutive matching n-gram shingles are merged into one run when they
    advance together in the reference (same diagonal).
    """
    if n < 1:
        raise ValueError("n must be at least 1")
    index: dict[tuple[str, ...], list[int]] = {}
    for j in range(len(ref_tokens) - n + 1):
        index.setdefault(tuple(ref_tokens[j : j + n]), []).append(j)

    found: list[Overlap] = []
    run_start = -1
    run_ref = -1
    active: set[int] = set()  # reference positions of the current shingle in the run
    last = -1

    def close() -> None:
        if run_start >= 0:
            length = last - run_start + n
            words = new_tokens[run_start : run_start + length]
            found.append(Overlap(run_start, run_ref, length, " ".join(words)))

    for i in range(len(new_tokens) - n + 1):
        positions = index.get(tuple(new_tokens[i : i + n]))
        if not positions:
            close()
            run_start, active = -1, set()
            continue
        follow = {p for p in positions if p - 1 in active} if run_start >= 0 else set()
        if follow:
            active = follow
        else:
            close()
            run_start, run_ref, active = i, min(positions), set(positions)
        last = i
    close()
    return found


# --- Files and CLI -----------------------------------------------------------


@dataclass
class Doc:
    """A tokenised file with the line of each token."""

    path: Path
    tokens: list[str]
    lines: list[int]
    stop: set[str]


def load(path: Path) -> Doc:
    """Reads and tokenises one ``.tex`` or ``.md`` file."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    stripped = strip_markdown(raw) if path.suffix.lower() == ".md" else strip_latex(raw)
    toks, lines = tokens_with_lines(mask_identifiers(stripped))
    return Doc(path, toks, lines, identifier_stopset(raw))


def _drop(doc: Doc, stop: set[str]) -> None:
    keep = [i for i, t in enumerate(doc.tokens) if t not in stop]
    doc.tokens = [doc.tokens[i] for i in keep]
    doc.lines = [doc.lines[i] for i in keep]


def _display(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def expand_refs(refs: Iterable[Path]) -> list[Path]:
    """Expands directories into their ``.tex`` and ``.md`` files."""
    out: list[Path] = []
    for ref in refs:
        if ref.is_dir():
            out += sorted([*ref.glob("*.tex"), *ref.glob("*.md")])
        else:
            out.append(ref)
    return out


def default_refs(new_files: Iterable[Path]) -> list[Path]:
    """The working report plus all chapter files that are not NEW."""
    new = {p.resolve() for p in new_files}
    chapters = sorted(
        p for p in DEFAULT_TEX_DIR.glob("*.tex") if p.resolve() not in new
    )
    return [DEFAULT_NOTES, *chapters]


def run(
    new_files: Sequence[Path], refs: Sequence[Path], n: int
) -> list[dict[str, object]]:
    """Returns the findings, sorted by file, line and reference."""
    new_docs = [load(p) for p in new_files]
    ref_docs = [load(p) for p in refs]
    stop: set[str] = set()
    for doc in (*new_docs, *ref_docs):
        stop |= doc.stop
    for doc in (*new_docs, *ref_docs):
        _drop(doc, stop)

    findings: list[dict[str, object]] = []
    for nd in new_docs:
        for rd in ref_docs:
            if rd.path.resolve() == nd.path.resolve():
                continue
            for ov in find_overlaps(nd.tokens, rd.tokens, n):
                findings.append(
                    {
                        "file": _display(nd.path),
                        "line": nd.lines[ov.start],
                        "words": ov.length,
                        "ref": _display(rd.path),
                        "ref_line": rd.lines[ov.ref_start],
                        "text": ov.text,
                    }
                )
    findings.sort(key=lambda f: (str(f["file"]), int(str(f["line"])), str(f["ref"])))
    return findings


def format_finding(f: dict[str, object]) -> str:
    """One output line for a finding."""
    return (
        f"{f['file']}:{f['line']}: {f['words']} słów wspólnych z "
        f'{f["ref"]}:{f["ref_line"]}: "{f["text"]}"'
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point. Returns 1 when any overlap is found."""
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0] if __doc__ else None
    )
    parser.add_argument("new", nargs="+", type=Path, help="new LaTeX file(s)")
    parser.add_argument(
        "--ref", action="append", type=Path, default=[], help="reference file or dir"
    )
    parser.add_argument("--min-words", type=int, default=8)
    parser.add_argument(
        "--json", type=Path, default=None, help="write findings as JSON"
    )
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    refs = expand_refs(args.ref) if args.ref else default_refs(args.new)
    findings = run(args.new, refs, args.min_words)
    for f in findings:
        print(format_finding(f))
    print(f"Razem: {len(findings)} wspólnych sekwencji (min. {args.min_words} słów)")
    if args.json:
        args.json.write_text(
            json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
