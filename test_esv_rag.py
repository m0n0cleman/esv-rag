#!/usr/bin/env python3
"""Smoke/contract tests for ~/.local/bin/query-esv on esv_rag.sqlite."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

WRAPPER = Path.home() / ".local/bin/query-esv"


def run_query(*args: str) -> dict:
    proc = subprocess.run(
        [str(WRAPPER), *args, "--json"],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_global_grace_query() -> None:
    data = run_query("Romans grace", "-n", "5", "--exclude-footnotes")
    rows = data["results"]
    assert data["count"] > 0
    hashes = [r["content_hash"] for r in rows]
    assert len(set(hashes)) == len(rows), "Duplicate content_hash in results"
    for r in rows:
        assert r["chapter_title"] != "Footnotes"
        assert not (r.get("citation_span") or "").startswith("OEBPS/")
        assert r.get("id"), "Missing chunk id"


def test_book_scoped_query() -> None:
    data = run_query("grace", "--book", "Romans", "-n", "5", "--exclude-footnotes")
    assert data["book_filter"] == "Romans"
    rows = data["results"]
    assert len(rows) > 0
    hashes = [r["content_hash"] for r in rows]
    assert len(set(hashes)) == len(rows), "Duplicate content_hash in --book results"
    for r in rows:
        assert r["chapter_title"] == "Romans"
        assert (r.get("citation_span") or "").startswith("Romans")


def test_empty_fallback_query() -> None:
    data = run_query("xyznonexistenttermqqq", "-n", "3", "--exclude-footnotes")
    assert data["count"] == 0
    assert data["results"] == []


def test_galatians_split_chunk_citation_span() -> None:
    target_id = "esv_classic_reference_bible_2:179:0002"
    data = run_query(
        "justified by works of the law",
        "--book",
        "Galatians",
        "-n",
        "5",
        "--exclude-footnotes",
    )
    by_id = {row["id"]: row for row in data["results"]}
    assert target_id in by_id, f"Expected {target_id} in results, got {list(by_id)}"
    span = by_id[target_id].get("citation_span") or ""
    assert span.startswith("Galatians ") and ":" in span, (
        f"Expected CHAPTER:VERSE span for {target_id}, got {span!r}"
    )


def test_romans_orphan_spine_chunk_citation_span() -> None:
    target_id = "esv_classic_reference_bible_3:327:0009"
    data = run_query(
        "grace reigning righteousness",
        "--book",
        "Romans",
        "-n",
        "5",
        "--exclude-footnotes",
    )
    by_id = {row["id"]: row for row in data["results"]}
    assert target_id in by_id, f"Expected {target_id} in results, got {list(by_id)}"
    span = by_id[target_id].get("citation_span") or ""
    assert span.startswith("Romans 5:") and any(ch.isdigit() for ch in span.split(":", 1)[1]), (
        f"Expected Romans 5 CHAPTER:VERSE span for {target_id}, got {span!r}"
    )


def test_query_esv_no_intra_row_splices(cli: str = "query-esv") -> None:
    import json, re, subprocess
    chapters = [("Romans", 1), ("Galatians", 2), ("John", 3), ("Ephesians", 2)]
    word_re = re.compile(r"[a-z’']+")
    failures = []
    for book, chapter in chapters:
        spec = f"{book} {chapter}"
        proc = subprocess.run(
            [cli, "--book", book, "--chapter", str(chapter), "--json", spec],
            text=True, capture_output=True, check=False,
        )
        if proc.returncode != 0:
            failures.append(f"{spec}: rc={proc.returncode} stderr={proc.stderr.strip()}")
            continue
        text = (json.loads(proc.stdout).get("text") or "")
        words = word_re.findall(text.lower())
        seen, dups = {}, 0
        for i in range(len(words) - 14):
            gram = tuple(words[i : i + 15])
            if gram in seen and (i - seen[gram]) < 250:
                dups += 1
            seen[gram] = i
        if dups != 0:
            failures.append(f"{spec}: near_dup_15={dups}")
    assert not failures, "Splice regressions: " + "; ".join(failures)


if __name__ == "__main__":
    test_query_esv_no_intra_row_splices()
    test_global_grace_query()
    test_book_scoped_query()
    test_empty_fallback_query()
    test_romans_orphan_spine_chunk_citation_span()
    test_galatians_split_chunk_citation_span()
    print("OK: all query-esv contract tests passed")
