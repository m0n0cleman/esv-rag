#!/usr/bin/env python3
"""Verify chunk IDs, classic BOOK CHAPTER:VERSEsubverse prefix, and quoted text against esv_rag.sqlite."""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from urllib.parse import quote

CHUNK_ID_RE = re.compile(r"\besv_[a-z0-9_]+:\d+:\d+\b", re.IGNORECASE)
CLASSIC_REF_BEFORE_ID_RE = re.compile(
    r"(?:^|[\s(\[•\-\u2013\u2014*])"
    r"((?:[1-3]\s+)?(?:Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|"
    r"Samuel|Kings|Chronicles|Ezra|Nehemiah|Esther|Job|Psalms?|Proverbs|Ecclesiastes|"
    r"Song of Solomon|Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|"
    r"Jonah|Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|Matthew|Mark|Luke|"
    r"John|Acts|Romans|Corinthians|Galatians|Ephesians|Philippians|Colossians|Thessalonians|"
    r"Timothy|Titus|Philemon|Hebrews|James|Peter|Jude|Revelation)\s+\d+:\d+[a-z]?)"
    r"\s*(?:\||;|—|–|-|\s+)?$",
    re.IGNORECASE,
)
QUOTE_SPAN_RE = re.compile(r'["“]([^"”\n]{12,})["”]')
BLOCKQUOTE_RE = re.compile(r"(?m)^>\s*(.+)$")
FOOTNOTE_MARKER_RE = re.compile(r"\[\d+\]|\b[a-z](?=\s+[A-Z])")
BOOK_PREFIX_RE = re.compile(
    r"\b((?:[1-3]\s+)?(?:Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|"
    r"Samuel|Kings|Chronicles|Ezra|Nehemiah|Esther|Job|Psalms?|Proverbs|Ecclesiastes|"
    r"Song of Solomon|Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|"
    r"Jonah|Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|Matthew|Mark|Luke|"
    r"John|Acts|Romans|Corinthians|Galatians|Ephesians|Philippians|Colossians|Thessalonians|"
    r"Timothy|Titus|Philemon|Hebrews|James|Peter|Jude|Revelation))\b",
    re.IGNORECASE,
)



def _normalize_quote_text(s: str) -> str:
    s = (
        s.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    # Remove bracketed ESV footnote/cross-ref markers like [1] or [a]
    s = re.sub(r"\[[^\]]{1,6}\]\s*", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip().lower()
def open_ro_db(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{quote(str(db_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def normalize_book(name: str | None) -> str:
    s = (name or "").strip().lower()
    if s == "psalms":
        return "psalm"
    return s


def normalize_text(text: str, *, strip_markers: bool = False) -> str:
    s = unicodedata.normalize("NFKC", text).lower()
    if strip_markers:
        s = FOOTNOTE_MARKER_RE.sub(" ", s)
    s = s.replace("…", " ").replace("...", " ")
    s = re.sub(r"[\u2010-\u2015\-–—]+", " ", s)
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _clean_md(text: str) -> str:
    return re.sub(r"\\([_*{}\[\]()#+.!-])", r"\1", text).replace("**", "").replace("`", "")


def extract_cited_ids(text: str) -> list[str]:
    text = _clean_md(text)
    seen: set[str] = set()
    ordered: list[str] = []
    for match in CHUNK_ID_RE.finditer(text):
        cid = match.group(0)
        if cid not in seen:
            seen.add(cid)
            ordered.append(cid)
    return ordered


def extract_classic_ref_before_id(text: str, cid: str) -> str | None:
    cleaned = _clean_md(text)
    idx = cleaned.find(cid)
    if idx == -1:
        return None
    raw_prefix = cleaned[max(0, idx - 120) : idx]
    prefix = re.sub(r"(?i)\b(?:citation|source|ref)\s*:\s*", "", raw_prefix).rstrip(" \t\r\n|;—–-([*`")
    m = re.search(
        r"((?:[1-3]\s+)?(?:Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|"
        r"Samuel|Kings|Chronicles|Ezra|Nehemiah|Esther|Job|Psalms?|Proverbs|Ecclesiastes|"
        r"Song of Solomon|Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|Obadiah|"
        r"Jonah|Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|Malachi|Matthew|Mark|Luke|"
        r"John|Acts|Romans|Corinthians|Galatians|Ephesians|Philippians|Colossians|Thessalonians|"
        r"Timothy|Titus|Philemon|Hebrews|James|Peter|Jude|Revelation)\s+\d+:\d+(?:[a-z]|[-–](?:\d+:)?\d+[a-z]?)?)\s*$",
        prefix,
        re.IGNORECASE,
    )
    return m.group(1).strip() if m else None


def infer_nearby_book(text: str, cid: str) -> str | None:
    ref = extract_classic_ref_before_id(text, cid)
    if ref:
        bm = BOOK_PREFIX_RE.search(ref)
        if bm:
            return normalize_book(bm.group(1))
    idx = text.find(cid)
    if idx == -1:
        return None
    window = text[max(0, idx - 120) : min(len(text), idx + len(cid) + 40)]
    matches = list(BOOK_PREFIX_RE.finditer(window))
    if not matches:
        return None
    return normalize_book(matches[-1].group(1))


def extract_quotes(text: str, min_words: int) -> list[tuple[str, list[str]]]:
    candidates: list[tuple[int, int, str]] = []
    for match in QUOTE_SPAN_RE.finditer(text):
        candidates.append((match.start(), match.end(), match.group(1)))
    for match in BLOCKQUOTE_RE.finditer(text):
        raw = match.group(1).strip().strip('"“”')
        if re.match(r"(?i)^(?:citation|source|ref)\s*:", raw):
            continue
        candidates.append((match.start(), match.end(), raw))

    candidates.sort(key=lambda item: item[0])
    results: list[tuple[str, list[str]]] = []
    seen_norm: set[str] = set()

    for start, end, raw_quote in candidates:
        if '(' in raw_quote or ')' in raw_quote:
            continue
        norm_q = normalize_text(raw_quote)
        if len(norm_q.split()) < min_words or norm_q in seen_norm:
            continue
        seen_norm.add(norm_q)
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        if line_end == -1:
            line_end = len(text)
        line_ids = extract_cited_ids(text[line_start:line_end])
        if line_ids:
            scoped_ids = line_ids
        else:
            window = text[max(0, start - 240) : min(len(text), end + 240)]
            scoped_ids = extract_cited_ids(window)
        results.append((raw_quote, scoped_ids))

    return results


def quote_matches_chunk(raw_quote: str, chunk_text: str) -> bool:
    q = normalize_text(raw_quote, strip_markers=True)
    t = normalize_text(chunk_text, strip_markers=True)
    if q and t and q in t:
        return True
    q2 = _normalize_quote_text(raw_quote)
    t2 = _normalize_quote_text(chunk_text)
    return bool(q2 and t2 and q2 in t2)
# === V2_SCHEMA_ADAPTER ===
_V2_BOOK_CODES = {
    "genesis": "GEN", "exodus": "EXO", "leviticus": "LEV", "numbers": "NUM",
    "deuteronomy": "DEU", "joshua": "JOS", "judges": "JDG", "ruth": "RUT",
    "1 samuel": "1SA", "2 samuel": "2SA", "1 kings": "1KI", "2 kings": "2KI",
    "1 chronicles": "1CH", "2 chronicles": "2CH", "ezra": "EZR", "nehemiah": "NEH",
    "esther": "EST", "job": "JOB", "psalms": "PSA", "psalm": "PSA",
    "proverbs": "PRO", "ecclesiastes": "ECC", "song of solomon": "SNG",
    "isaiah": "ISA", "jeremiah": "JER", "lamentations": "LAM", "ezekiel": "EZK",
    "daniel": "DAN", "hosea": "HOS", "joel": "JOL", "amos": "AMO",
    "obadiah": "OBA", "jonah": "JON", "micah": "MIC", "nahum": "NAH",
    "habakkuk": "HAB", "zephaniah": "ZEP", "haggai": "HAG", "zechariah": "ZEC",
    "malachi": "MAL", "matthew": "MAT", "mark": "MRK", "luke": "LUK",
    "john": "JHN", "acts": "ACT", "romans": "ROM", "1 corinthians": "1CO",
    "2 corinthians": "2CO", "galatians": "GAL", "ephesians": "EPH",
    "philippians": "PHP", "colossians": "COL", "1 thessalonians": "1TH",
    "2 thessalonians": "2TH", "1 timothy": "1TI", "2 timothy": "2TI",
    "titus": "TIT", "philemon": "PHM", "hebrews": "HEB", "james": "JAS",
    "1 peter": "1PE", "2 peter": "2PE", "1 john": "1JN", "2 john": "2JN",
    "3 john": "3JN", "jude": "JUD", "revelation": "REV",
}

def detect_db_schema(conn: sqlite3.Connection, requested: str = "auto") -> str:
    if requested in ("v1", "v2"):
        return requested
    names = {
        r[0]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
    }
    if "chunks" in names:
        return "v1"
    if "verses" in names:
        return "v2"
    raise ValueError("Unsupported SQLite schema: neither 'chunks' nor 'verses' found")


# === V2_QUOTE_SPAN_HELPER ===
_V2_VERSE_LINE_RE = re.compile(r"^[A-Z0-9]+-\d+-\d+(?::\d+)?\s*:\s*", re.MULTILINE)
_V2_QUOTE_RE = re.compile(r'["“]([^"”\r\n]{1,400})["”]')

def _extract_v2_quotes_by_verse(text: str) -> list[tuple[str | None, str]]:
    """Return (address, quote) pairs scoped to a single verse line/block."""
    matches = list(_V2_VERSE_LINE_RE.finditer(text))
    if not matches:
        return [(None, m.group(1).strip()) for m in _V2_QUOTE_RE.finditer(text)]
    out: list[tuple[str | None, str]] = []
    for i, m in enumerate(matches):
        addr = m.group(0).split(":", 1)[0].strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[start:end]
        for qm in _V2_QUOTE_RE.finditer(block):
            q = " ".join(qm.group(1).split())
            if q:
                out.append((addr, q))
    return out

def verify_v2_response(db_path: Path, text: str, strict_quotes: bool = False, min_quote_words: int = 4) -> int:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        addresses = sorted(set(re.findall(r"\b[1-3]?[A-Z]{2,3}-\d+-\d+(?:[a-z]+)?\b", text)))
        if not addresses:
            print("FAIL: no v2 verse addresses found in response", file=sys.stderr)
            return 1
        placeholders = ",".join("?" for _ in addresses)
        rows = conn.execute(
            f"SELECT address, text FROM verses WHERE translation = 'ESV' AND address IN ({placeholders})",
            addresses,
        ).fetchall()
        found = {r[0]: r[1] for r in rows}
        missing = [a for a in addresses if a not in found]
        if missing:
            print(f"FAIL: unknown v2 addresses: {missing}", file=sys.stderr)
            return 1
        if strict_quotes:
            norm = lambda s: " ".join(re.sub(r"[^\w\s]", " ", s.lower()).split())
            combined = " ".join(norm(v) for v in found.values())
            for addr, q in _extract_v2_quotes_by_verse(text):
                if len(q.split()) >= min_quote_words:
                    nq = norm(q)
                    scope = norm(found[addr]) if addr and addr in found else combined
                    if nq and nq not in scope:
                        print(f"WARN: QUOTE_MISMATCH in v2 verses ({addr or 'doc'}): {q!r}")
        print(f"PASS: verified {len(addresses)}/{len(addresses)} v2 addresses")
        return 0
    finally:
        conn.close()

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("response_file", type=Path)
    parser.add_argument("-d", "--db", type=Path, default=Path(__file__).resolve().parent / "esv_rag.sqlite")
    parser.add_argument("--allow-footnotes", action="store_true")
    parser.add_argument("--strict-book", action="store_true")
    parser.add_argument("--strict-quotes", action="store_true")
    parser.add_argument("--strict-ref-format", action="store_true")
    parser.add_argument("--min-quote-words", type=int, default=4)
    parser.add_argument("--schema", choices=["auto", "v1", "v2"], default="auto")
    args = parser.parse_args()
    if args.db.exists():
        _c = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
        try:
            _s = detect_db_schema(_c, args.schema)
        finally:
            _c.close()
        if _s == "v2":
            return verify_v2_response(
                args.db,
                args.response_file.read_text(encoding="utf-8"),
                strict_quotes=args.strict_quotes,
                min_quote_words=args.min_quote_words,
            )

    text = _clean_md(args.response_file.read_text(encoding="utf-8"))
    cited_ids = extract_cited_ids(text)
    if not cited_ids:
        print("FAIL: no chunk IDs found in response", file=sys.stderr)
        return 1

    conn = open_ro_db(args.db)
    try:
        placeholders = ",".join("?" for _ in cited_ids)
        rows = conn.execute(
            f"SELECT id, content_hash, book_title, chapter_title, href, chunk_index, text FROM chunks WHERE id IN ({placeholders})",
            cited_ids,
        ).fetchall()
    finally:
        conn.close()

    by_id = {r["id"]: dict(r) for r in rows}
    failures: list[str] = []

    for cid in cited_ids:
        row = by_id.get(cid)
        if not row:
            failures.append(f"MISSING: {cid} not found in chunks")
            continue

        chapter = row.get("chapter_title") or ""
        if chapter == "Footnotes" and not args.allow_footnotes:
            failures.append(f"FOOTNOTE: {cid} points to Footnotes")

        classic_ref = extract_classic_ref_before_id(text, cid)
        if not classic_ref:
            msg = f"MISSING_CLASSIC_REF: {cid} lacks BOOK CHAPTER:VERSEsubverse prefix before chunk ID"
            if args.strict_ref_format:
                failures.append(msg)
            else:
                print(f"WARN: {msg}")

        inferred_book = infer_nearby_book(text, cid)
        db_book = normalize_book(chapter)
        if inferred_book and db_book and not db_book.startswith("oebps/") and inferred_book != db_book:
            msg = f"BOOK_MISMATCH: {cid} cited near '{inferred_book}' but DB chapter_title is '{chapter}'"
            if args.strict_book:
                failures.append(msg)
            else:
                print(f"WARN: {msg}")

        print(
            f"OK: {classic_ref or 'NONE'} | {cid} -> chapter={chapter!r} | "
            f"hash={str(row.get('content_hash', ''))[:12]}"
        )

    quotes = extract_quotes(text, args.min_quote_words)
    for raw_quote, nearby_ids in quotes:
        scope_ids = [cid for cid in nearby_ids if cid in by_id] or list(by_id.keys())
        matched_ids = [cid for cid in scope_ids if quote_matches_chunk(raw_quote, by_id[cid].get("text") or "")]
        preview = raw_quote if len(raw_quote) <= 72 else raw_quote[:69] + "..."
        if matched_ids:
            print(f"QUOTE_OK: {preview!r} (matched {matched_ids[0]})")
        else:
            msg = f"QUOTE_MISMATCH: {preview!r} not found in chunks.text for {scope_ids}"
            if args.strict_quotes:
                failures.append(msg)
            else:
                print(f"WARN: {msg}")

    if failures:
        print("\nFAILED CHECKS:", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 2

    print(f"\nPASS: verified {len(cited_ids)}/{len(cited_ids)} cited chunk IDs and audited {len(quotes)} quotes")
    return 0


if __name__ == "__main__":
    sys.exit(main())


