"""Unit tests of the word-overlap checker."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import check_overlap as co  # noqa: E402


def words(n: int, prefix: str = "w") -> list[str]:
    """n distinct fake words."""
    return [f"{prefix}{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(n)]


def test_strip_removes_cite_ref_label_and_comments() -> None:
    src = (
        "Tekst \\cite{abc} dalej~\\ref{fig:x} \\label{sec:y} koniec % ukryty komentarz\n"
        "druga linia 50\\% wartości\n"
    )
    out = co.strip_latex(src)
    assert "abc" not in out and "fig" not in out and "sec" not in out
    assert "ukryty" not in out
    assert "50%" in out  # escaped percent is not a comment


def test_strip_drops_equation_and_keeps_formatting_text() -> None:
    src = (
        "\\section{Wstęp}\nTo jest \\textit{ważne} i \\emph{pilne}.\n"
        "\\begin{equation}\n x = \\frac{a}{b} \\label{eq:x}\n\\end{equation}\n"
        "Po równaniu \\texttt{PutObject} kod.\n"
    )
    out = co.strip_latex(src)
    assert "Wstęp" in out and "ważne" in out and "pilne" in out
    assert "frac" not in out and "PutObject" not in out
    assert out.count("\n") == src.count("\n")  # line numbers preserved


def test_strip_tabular_spec_but_keeps_cells() -> None:
    src = "\\begin{table}[h]\n\\begin{tabular}{|l|p{3cm}|}\nalfa & beta \\\\\n\\end{tabular}\n\\end{table}"
    out = co.strip_latex(src)
    assert "alfa" in out and "beta" in out
    assert "3cm" not in out and "tabular" not in out


def test_strip_markdown_code_and_links() -> None:
    src = "Użyj `PutObject` oraz [dokumentacji](https://example.com/x) teraz.\n```\nkod blok\n```\n"
    out = co.strip_markdown(src)
    assert "dokumentacji" in out and "example" not in out
    assert "PutObject" not in out and "kod" not in out


def test_tokens_polish_and_digits() -> None:
    assert co.tokens("Zażółć GĘŚLĄ jaźń, s3 i 42 oraz x2y") == [
        "zażółć",
        "gęślą",
        "jaźń",
        "i",
        "oraz",
    ]


def test_identifier_exclusion() -> None:
    raw = "Wywołanie PutObject w DynamoDB zapisuje ai_worker/db.py oraz \\texttt{klucz} i `sekret`."
    stop = co.identifier_stopset(raw)
    assert {"putobject", "dynamodb", "klucz", "sekret"} <= stop
    masked = co.mask_identifiers(co.strip_latex(raw.replace("`sekret`", "")))
    toks = co.tokens(masked)
    assert "putobject" not in toks and "dynamodb" not in toks
    assert "ai" not in toks and "py" not in toks
    assert "wywołanie" in toks and "zapisuje" in toks


def test_eight_word_phrase_found_seven_not() -> None:
    phrase = words(8, "p")
    ref = words(5, "r") + phrase + words(5, "s")
    new = words(4, "n") + phrase + words(4, "m")
    found = co.find_overlaps(new, ref, 8)
    assert len(found) == 1 and found[0].length == 8 and found[0].start == 4
    assert found[0].ref_start == 5
    assert co.find_overlaps(new, ref, 8) != []
    short = words(7, "q")
    assert co.find_overlaps(words(3, "n") + short, words(3, "r") + short, 8) == []


def test_long_run_merges_into_one_finding() -> None:
    phrase = words(12, "p")
    new = words(3, "n") + phrase + words(3, "m")
    ref = words(2, "r") + phrase
    found = co.find_overlaps(new, ref, 8)
    assert len(found) == 1
    assert found[0].length == 12
    assert found[0].text == " ".join(phrase)


def test_separate_runs_are_not_merged() -> None:
    a, b = words(9, "a"), words(9, "b")
    found = co.find_overlaps(a + ["x1"] + b, a + ["y1"] + b, 8)
    assert [o.length for o in found] == [9, 9]


def test_polish_diacritics_end_to_end(tmp_path: Path) -> None:
    sentence = "zażółć gęślą jaźń oraz żółte łódki płyną przez szerokie morze"
    new = tmp_path / "new.tex"
    new.write_text(
        f"\\section{{A}}\nInny początek.\n{sentence.title()} \\cite{{k}}.\n",
        encoding="utf-8",
    )
    ref = tmp_path / "ref.md"
    ref.write_text(f"# Notatki\n\nTutaj: **{sentence}**, koniec.\n", encoding="utf-8")
    findings = co.run([new], [ref], 8)
    assert len(findings) == 1
    assert findings[0]["words"] == 10 and findings[0]["line"] == 3
    assert "zażółć gęślą" in str(findings[0]["text"])
    assert co.main([str(new), "--ref", str(ref)]) == 1


def test_no_overlap_exit_code_zero(tmp_path: Path) -> None:
    new = tmp_path / "n.tex"
    new.write_text(
        "jedna dwie trzy cztery pięć sześć siedem osiem dziewięć\n", encoding="utf-8"
    )
    ref = tmp_path / "r.tex"
    ref.write_text(
        "zupełnie inny tekst bez wspólnych słów w ogóle tutaj dzisiaj\n",
        encoding="utf-8",
    )
    assert co.main([str(new), "--ref", str(ref)]) == 0
