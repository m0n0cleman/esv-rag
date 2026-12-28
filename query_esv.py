#!/usr/bin/env python3
"""Read-only FTS5 + vector (RRF) query helper for esv_rag.sqlite with citation spans."""

from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import struct
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

STOPWORDS = {
    "a", "about", "an", "and", "are", "as", "at", "be", "by", "does", "for",
    "from", "how", "in", "into", "is", "it", "of", "on", "or", "say", "says",
    "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "to", "was", "what", "when", "where", "which", "who", "why", "with",
}

TOKEN_RE = re.compile(r"[A-Za-z0-9']+")
FTS_OPERATORS = {"AND", "OR", "NOT", "NEAR"}

BIBLE_BOOK_NUMBERS: dict[str, str] = {
    "01": "Genesis", "02": "Exodus", "03": "Leviticus", "04": "Numbers", "05": "Deuteronomy",
    "06": "Joshua", "07": "Judges", "08": "Ruth", "09": "1 Samuel", "10": "2 Samuel",
    "11": "1 Kings", "12": "2 Kings", "13": "1 Chronicles", "14": "2 Chronicles", "15": "Ezra",
    "16": "Nehemiah", "17": "Esther", "18": "Job", "19": "Psalm", "20": "Proverbs",
    "21": "Ecclesiastes", "22": "Song of Solomon", "23": "Isaiah", "24": "Jeremiah",
    "25": "Lamentations", "26": "Ezekiel", "27": "Daniel", "28": "Hosea", "29": "Joel",
    "30": "Amos", "31": "Obadiah", "32": "Jonah", "33": "Micah", "34": "Nahum",
    "35": "Habakkuk", "36": "Zephaniah", "37": "Haggai", "38": "Zechariah", "39": "Malachi",
    "40": "Matthew", "41": "Mark", "42": "Luke", "43": "John", "44": "Acts",
    "45": "Romans", "46": "1 Corinthians", "47": "2 Corinthians", "48": "Galatians",
    "49": "Ephesians", "50": "Philippians", "51": "Colossians", "52": "1 Thessalonians",
    "53": "2 Thessalonians", "54": "1 Timothy", "55": "2 Timothy", "56": "Titus",
    "57": "Philemon", "58": "Hebrews", "59": "James", "60": "1 Peter", "61": "2 Peter",
    "62": "1 John", "63": "2 John", "64": "3 John", "65": "Jude", "66": "Revelation",
}

OEBPS_BOOK_RE = re.compile(
    r"(?:^|/)b(?P<num>\d{2})\.\d+\.(?P<slug>[A-Za-z0-9]+)\.text\.x?html?$",
    re.IGNORECASE,
)

SLUG_OVERRIDES: dict[str, str] = {
    "1samuel": "1 Samuel", "2samuel": "2 Samuel",
    "1kings": "1 Kings", "2kings": "2 Kings",
    "1chronicles": "1 Chronicles", "2chronicles": "2 Chronicles",
    "songofsolomon": "Song of Solomon", "psalms": "Psalm", "psalm": "Psalm",
    "1corinthians": "1 Corinthians", "2corinthians": "2 Corinthians",
    "1thessalonians": "1 Thessalonians", "2thessalonians": "2 Thessalonians",
    "1timothy": "1 Timothy", "2timothy": "2 Timothy",
    "1peter": "1 Peter", "2peter": "2 Peter",
    "1john": "1 John", "2john": "2 John", "3john": "3 John",
}

CHAPTER_HEADER_RE = re.compile(
    r"\b(?:[1-3]\s+)?(?:GENESIS|EXODUS|LEVITICUS|NUMBERS|DEUTERONOMY|JOSHUA|JUDGES|RUTH|"
    r"SAMUEL|KINGS|CHRONICLES|EZRA|NEHEMIAH|ESTHER|JOB|PSALMS?|PROVERBS|ECCLESIASTES|"
    r"SONG OF SOLOMON|ISAIAH|JEREMIAH|LAMENTATIONS|EZEKIEL|DANIEL|HOSEA|JOEL|AMOS|"
    r"OBADIAH|JONAH|MICAH|NAHUM|HABAKKUK|ZEPHANIAH|HAGGAI|ZECHARIAH|MALACHI|MATTHEW|"
    r"MARK|LUKE|JOHN|ACTS|ROMANS|CORINTHIANS|GALATIANS|EPHESIANS|PHILIPPIANS|COLOSSIANS|"
    r"THESSALONIANS|TIMOTHY|TITUS|PHILEMON|HEBREWS|JAMES|PETER|JUDE|REVELATION)\s+(\d{1,3})\b"
)

INLINE_NOTE_RE = re.compile(
    r"\b(?:Gen|Ex|Lev|Num|Deut|Josh|Judg|Ruth|1?\s*Sam|1?\s*Kgs|1?\s*Chr|Ezra|Neh|Esth|Job|Ps|Prov|Eccl|Song|Isa|Jer|Lam|Ezek|Dan|Hos|Joel|Amos|Obad|Jonah|Mic|Nah|Hab|Zeph|Hag|Zech|Mal|Matt|Mark|Luke|John|Acts|Rom|1?\s*Cor|Gal|Eph|Phil|Col|1?\s*Thess|1?\s*Tim|Titus|Phlm|Heb|Jas|1?\s*Pet|1?\s*Jn|Jude|Rev)\.?\s+\d+:\d+\s*\[\d+\]"
)

VERSE_MARKER_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s.;:”\"\)]))(?:\[\d+\]\s*)?(\d{1,3})(?=\s+(?:[a-z]\s+)?(?:[A-Z“\"\[][A-Za-z]|[a-z]{2,})|(?:[A-Z“\"\[][A-Za-z]|[a-z]{2,}))"
)
def normalize_book_title(chapter_title: str | None, href: str | None = None) -> str:
    """Return a clean book name from chapter_title, falling back to href/OEBPS parsing."""
    raw = (chapter_title or "").strip()
    if raw and not raw.startswith("OEBPS/"):
        return "Psalm" if raw.lower() == "psalms" else raw

    for candidate in (raw, (href or "").strip()):
        if not candidate:
            continue
        match = OEBPS_BOOK_RE.search(candidate)
        if not match:
            continue
        num = match.group("num")
        slug = match.group("slug").lower()
        if num in BIBLE_BOOK_NUMBERS:
            return BIBLE_BOOK_NUMBERS[num]
        if slug in SLUG_OVERRIDES:
            return SLUG_OVERRIDES[slug]
        return match.group("slug")

    return raw


def matches_book_filter(
    chapter_title: str | None,
    href: str | None,
    book_filter: str | None,
) -> bool:
    if not book_filter:
        return True
    target = normalize_book_title(book_filter, None).lower()
    actual = normalize_book_title(chapter_title, href).lower()
    return bool(target) and actual == target


def extract_citation_span(
    chapter_title: str,
    text: str,
    href: str | None = None,
    fallback_chapter: int | None = None,
) -> str | None:
    if not text or chapter_title == "Footnotes":
        return None

    fn_pos = text.find("\nFootnotes")
    if fn_pos == -1:
        fn_pos = text.find("Footnotes ")
    scan_text = text[:fn_pos] if fn_pos > 0 else text
    note_m = INLINE_NOTE_RE.search(scan_text)
    if note_m:
        scan_text = scan_text[: note_m.start()]

    headers = [(m.start(), int(m.group(1))) for m in CHAPTER_HEADER_RE.finditer(scan_text)]
    first_header_pos = headers[0][0] if headers else None
    first_verse_match = VERSE_MARKER_RE.search(scan_text)
    first_verse_pos = first_verse_match.start() if first_verse_match else None
    effective_fallback = fallback_chapter
    if headers and fallback_chapter is not None:
        if fallback_chapter > headers[0][1]:
            effective_fallback = None
        elif (
            first_verse_pos is not None
            and first_header_pos is not None
            and first_verse_pos < first_header_pos
            and fallback_chapter == headers[0][1]
            and headers[0][1] > 1
        ):
            effective_fallback = headers[0][1] - 1
    current_chapter: int | None = effective_fallback
    switched_to_first_header = False

    spans: list[tuple[int, int]] = []
    h_idx = 0

    header_spans = [
        (hm.start(), hm.end()) for hm in CHAPTER_HEADER_RE.finditer(scan_text)
    ]
    for m in VERSE_MARKER_RE.finditer(scan_text):
        pos = m.start()
        if any(s <= pos < e or (s <= m.end() - 1 < e) for s, e in header_spans):
            continue
        just_switched_header = False
        if first_header_pos is not None and pos >= first_header_pos and not switched_to_first_header:
            current_chapter = headers[0][1]
            switched_to_first_header = True
            just_switched_header = True
        while h_idx < len(headers) and headers[h_idx][0] < pos:
            current_chapter = headers[h_idx][1]
            h_idx += 1
            just_switched_header = True

        verse = int(re.sub(r"^\[\d+\]\s*", "", m.group(1)))
        if verse < 1 or verse > 176:
            continue
        if not just_switched_header and spans and spans[-1][0] == current_chapter and verse < spans[-1][1] - 5:
            continue
        if current_chapter is not None:
            spans.append((current_chapter, verse))
        elif href and re.search(r"\.00\.", href):
            spans.append((1, verse))

    book = normalize_book_title(chapter_title, href).strip()
    if not spans:
        return book or None

    start_ch, start_v = spans[0]
    end_ch, end_v = spans[-1]

    if start_ch == end_ch:
        if start_v == end_v:
            return f"{book} {start_ch}:{start_v}"
        return f"{book} {start_ch}:{start_v}–{end_v}"
    return f"{book} {start_ch}:{start_v}–{end_ch}:{end_v}"


def build_fts_queries(raw_query: str) -> list[tuple[str, str]]:
    """Return ordered (mode, match_expr) candidates from strict to loose."""
    stripped = raw_query.strip()
    if not stripped:
        return []

    has_explicit_syntax = any(tok in FTS_OPERATORS for tok in stripped.split()) or '"' in stripped
    if has_explicit_syntax:
        return [("explicit", stripped)]

    raw_tokens = [t.strip("'").lower() for t in TOKEN_RE.findall(stripped)]
    tokens = [t for t in raw_tokens if len(t) > 1 and t not in STOPWORDS]
    if not tokens:
        tokens = [t for t in raw_tokens if t]
    if not tokens:
        return []

    unique_tokens = list(dict.fromkeys(tokens))
    if len(unique_tokens) == 1:
        return [("single", unique_tokens[0])]

    return [("AND", " AND ".join(unique_tokens)), ("OR", " OR ".join(unique_tokens))]


def open_ro_db(db_path: Path) -> sqlite3.Connection:
    uri = f"file:{quote(str(db_path.resolve()))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def query_fts(
    conn: sqlite3.Connection,
    raw_query: str,
    limit: int,
    exclude_footnotes: bool = False,
    book_filter: str | None = None,
) -> tuple[str, str, list[dict]]:
    footnote_clause = " AND c.chapter_title != 'Footnotes'" if exclude_footnotes else ""
    fetch_limit = max(limit * 6, 300) if book_filter else limit
    sql = f"""
    SELECT
        c.id,
        c.content_hash,
        c.book_title,
        c.chapter_title,
        c.href,
        c.chunk_index,
        bm25(chunks_fts) AS bm25_score,
        snippet(chunks_fts, 3, '[', ']', ' … ', 28) AS snippet,
        c.text
    FROM chunks_fts
    JOIN chunks AS c ON c.rowid = chunks_fts.rowid
    WHERE chunks_fts MATCH ?{footnote_clause}
    ORDER BY bm25_score
    LIMIT ?
    """

    candidates = build_fts_queries(raw_query)
    if not candidates:
        return ("empty", "", [])

    last_mode, last_expr = candidates[0]
    last_error: sqlite3.OperationalError | None = None

    for mode, expr in candidates:
        last_mode, last_expr = mode, expr
        try:
            rows = conn.execute(sql, (expr, fetch_limit)).fetchall()
        except sqlite3.OperationalError as exc:
            last_error = exc
            continue

        filtered = [
            dict(r)
            for r in rows
            if matches_book_filter(r["chapter_title"], r["href"], book_filter)
        ]
        if filtered:
            return (mode, expr, filtered[:limit])

    if last_error is not None:
        raise last_error
    return (last_mode, last_expr, [])


def embed_query(endpoint: str, model: str, text: str, timeout: float = 30.0) -> list[float]:
    url = endpoint.rstrip("/") + "/v1/embeddings"
    payload = json.dumps({"model": model, "input": [text]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    vec = [float(x) for x in data["data"][0]["embedding"]]
    norm = math.sqrt(sum(x * x for x in vec))
    return [x / norm for x in vec] if norm > 0.0 else vec


def unpack_f32(blob: bytes, dim: int) -> list[float]:
    return list(struct.unpack(f"<{dim}f", blob))


def dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def score_vectors(
    conn: sqlite3.Connection,
    query_vec: list[float],
    model: str | None,
    limit: int,
    exclude_footnotes: bool = False,
    book_filter: str | None = None,
) -> dict[str, tuple[int, float]]:
    where_parts: list[str] = []
    params: list[object] = []
    if model:
        where_parts.append("e.model = ?")
        params.append(model)
    if exclude_footnotes:
        where_parts.append("c.chapter_title != 'Footnotes'")

    where_sql = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
    sql = f"""
    SELECT e.content_hash, e.dim, e.vector, c.chapter_title, c.href
    FROM chunk_embeddings AS e
    JOIN chunks AS c ON c.content_hash = e.content_hash
    {where_sql}
    """
    rows = conn.execute(sql, params).fetchall()
    q_dim = len(query_vec)

    scored: list[tuple[str, float]] = []
    for row in rows:
        if not matches_book_filter(row["chapter_title"], row["href"], book_filter):
            continue
        dim = int(row["dim"])
        if dim != q_dim:
            continue
        vec = unpack_f32(row["vector"], dim)
        scored.append((row["content_hash"], dot(query_vec, vec)))

    scored.sort(key=lambda item: item[1], reverse=True)
    top = scored[:limit]
    return {h: (rank, sim) for rank, (h, sim) in enumerate(top, start=1)}


def fetch_chunks_by_hash(
    conn: sqlite3.Connection, hashes: list[str]
) -> dict[str, dict]:
    if not hashes:
        return {}
    placeholders = ",".join("?" for _ in hashes)
    sql = f"""
    SELECT id, content_hash, book_title, chapter_title, href, chunk_index, text
    FROM chunks
    WHERE content_hash IN ({placeholders})
    """
    rows = conn.execute(sql, hashes).fetchall()
    return {r["content_hash"]: dict(r) for r in rows}


def fuse_rrf(
    fts_rows: list[dict],
    vec_ranks: dict[str, tuple[int, float]],
    limit: int,
    rrf_k: int = 60,
    lex_weight: float = 1.0,
    vec_weight: float = 1.0,
    dedupe_hash: bool = True,
) -> list[dict]:
    by_hash: dict[str, dict] = {}
    fts_rank_map: dict[str, tuple[int, float]] = {}

    for rank, row in enumerate(fts_rows, start=1):
        h = row["content_hash"]
        if h not in fts_rank_map:
            fts_rank_map[h] = (rank, float(row["bm25_score"]))
        if h not in by_hash:
            by_hash[h] = dict(row)

    candidate_hashes = list(dict.fromkeys(list(fts_rank_map.keys()) + list(vec_ranks.keys())))
    fused: list[dict] = []

    for h in candidate_hashes:
        lex_rank, bm25_score = fts_rank_map.get(h, (None, None))
        vec_rank, cos_sim = vec_ranks.get(h, (None, None))

        rrf_score = 0.0
        if lex_rank is not None:
            rrf_score += lex_weight / (rrf_k + lex_rank)
        if vec_rank is not None:
            rrf_score += vec_weight / (rrf_k + vec_rank)

        entry = dict(by_hash.get(h, {"content_hash": h}))
        entry["lex_rank"] = lex_rank
        entry["vec_rank"] = vec_rank
        entry["cos_sim"] = cos_sim
        entry["rrf_score"] = rrf_score
        fused.append(entry)

    fused.sort(
        key=lambda item: (
            item["rrf_score"],
            -(item["bm25_score"] if item.get("bm25_score") is not None else 0.0),
            item["cos_sim"] if item.get("cos_sim") is not None else -1.0,
        ),
        reverse=True,
    )

    if dedupe_hash:
        seen: set[str] = set()
        unique: list[dict] = []
        for item in fused:
            h = item["content_hash"]
            if h in seen:
                continue
            seen.add(h)
            unique.append(item)
        fused = unique

    return fused[:limit]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", help="Natural-language prompt or FTS5 MATCH expression")
    parser.add_argument("-d", "--db", type=Path, default=Path(__file__).resolve().parent / "esv_rag.sqlite")
    parser.add_argument("-n", "--limit", type=int, default=5)
    parser.add_argument("--candidates", type=int, default=50)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument("--lex-weight", type=float, default=1.0)
    parser.add_argument("--vec-weight", type=float, default=1.0)
    parser.add_argument("--embed-endpoint", default=None)
    parser.add_argument("--embed-model", default=None)
    parser.add_argument("--book", default=None, help="Filter results to a single Bible book")
    parser.add_argument("--exclude-footnotes", action="store_true")
    parser.add_argument("--no-dedupe", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--chapter", type=int, help="Chapter/Psalm number for deterministic lookup")
    parser.add_argument("--passage", help="Passage reference for deterministic lookup (e.g., \"Psalm 28\", \"Romans 1\")")
    args = parser.parse_args()

    if getattr(args, "chapter", None) is not None:
        book_arg = args.book or args.passage or args.query
        db_path = Path(getattr(args, "d", None) or str(Path(__file__).resolve().parent / "esv_rag.sqlite"))
        hit = lookup_chapter_sections(db_path, book_arg, args.chapter)
        if not hit:
            print(f"Not found: {book_arg} {args.chapter}", file=sys.stderr)
            return 1
        if getattr(args, "json", False):
            print(json.dumps(hit, ensure_ascii=False, indent=2))
        else:
            print(f"[{hit['source_file']} | {hit['href']}]\n{hit['text']}")
        return 0
    normalized_book = normalize_book_title(args.book, None) if args.book else None

    conn = open_ro_db(args.db)
    try:
        try:
            mode, expr, fts_rows = query_fts(
                conn,
                args.query,
                limit=max(args.candidates, args.limit),
                exclude_footnotes=args.exclude_footnotes,
                book_filter=normalized_book,
            )
        except sqlite3.OperationalError as exc:
            print(f"FTS5 query error: {exc}", file=sys.stderr)
            return 2

        vec_ranks: dict[str, tuple[int, float]] = {}
        vec_status = "disabled"
        if args.embed_endpoint and args.embed_model:
            try:
                q_vec = embed_query(args.embed_endpoint, args.embed_model, args.query)
                vec_ranks = score_vectors(
                    conn,
                    q_vec,
                    model=args.embed_model,
                    limit=max(args.candidates, args.limit),
                    exclude_footnotes=args.exclude_footnotes,
                    book_filter=normalized_book,
                )
                vec_status = f"active ({len(vec_ranks)} candidates)" if vec_ranks else "empty"
            except Exception as exc:
                vec_status = f"error ({exc})"

        results = fuse_rrf(
            fts_rows=fts_rows,
            vec_ranks=vec_ranks,
            limit=args.limit,
            rrf_k=args.rrf_k,
            lex_weight=args.lex_weight,
            vec_weight=args.vec_weight,
            dedupe_hash=not args.no_dedupe,
        )

        missing_hashes = [r["content_hash"] for r in results if "text" not in r]
        if missing_hashes:
            hydrated = fetch_chunks_by_hash(conn, missing_hashes)
            for r in results:
                h = r["content_hash"]
                if h in hydrated:
                    merged = dict(hydrated[h])
                    merged.update(r)
                    r.clear()
                    r.update(merged)

        spine_chapters: dict[tuple[str, int], dict[int, int]] = {}
        spine_last_chapter: dict[tuple[str, int], int] = {}
        spine_href: dict[tuple[str, int], str] = {}
        id_spine_re = re.compile(r"^(esv_classic_reference_bible_\d+):(\d+):\d+$")
        ids_needing_meta = [
            r["id"] for r in results
            if r.get("id") and (not r.get("source_file") or r.get("spine_index") is None)
        ]
        meta_by_id: dict[str, tuple[str, int, int]] = {}
        if ids_needing_meta:
            q_marks = ",".join("?" for _ in ids_needing_meta)
            for cid, sf, sp, ci in conn.execute(
                f"SELECT id, source_file, spine_index, chunk_index FROM chunks WHERE id IN ({q_marks})",
                ids_needing_meta,
            ).fetchall():
                meta_by_id[cid] = (sf, sp, ci)
        for r in results:
            cid = r.get("id")
            if cid in meta_by_id:
                sf, sp, ci = meta_by_id[cid]
                r.setdefault("source_file", sf)
                if r.get("source_file") is None:
                    r["source_file"] = sf
                if r.get("spine_index") is None:
                    r["spine_index"] = sp
                if r.get("chunk_index") is None:
                    r["chunk_index"] = ci
            elif cid:
                m = id_spine_re.match(cid)
                if m:
                    r.setdefault("source_file", f"{m.group(1)}.epub")
                    if r.get("source_file") is None:
                        r["source_file"] = f"{m.group(1)}.epub"
                    if r.get("spine_index") is None:
                        r["spine_index"] = int(m.group(2))

        needed_spines = {
            (r.get("source_file"), r.get("spine_index"))
            for r in results
            if r.get("source_file") and r.get("spine_index") is not None
        }
        for src_file, sp_idx in needed_spines:
            prior_rows = conn.execute(
                "SELECT chunk_index, chapter_title, href, text FROM chunks "
                "WHERE source_file = ? AND spine_index = ? ORDER BY chunk_index",
                (src_file, sp_idx),
            ).fetchall()
            chap_map: dict[int, int] = {}
            running_ch: int | None = None
            for c_idx, c_title, c_href, c_text in prior_rows:
                c_book = normalize_book_title(c_title, c_href)
                if c_book == "Footnotes" or not c_text:
                    if running_ch is not None:
                        chap_map[c_idx] = running_ch
                    continue
                fn_i = c_text.find("\nFootnotes")
                c_scan = c_text[:fn_i] if fn_i > 0 else c_text
                c_headers = [int(m.group(1)) for m in CHAPTER_HEADER_RE.finditer(c_scan)]
                if c_headers:
                    running_ch = c_headers[-1]
                if running_ch is not None:
                    chap_map[c_idx] = running_ch
            spine_chapters[(src_file, sp_idx)] = chap_map
            if chap_map:
                spine_last_chapter[(src_file, sp_idx)] = chap_map[max(chap_map)]
            if prior_rows:
                spine_href[(src_file, sp_idx)] = prior_rows[0][2] or ""

        for src_file, sp_idx in sorted(needed_spines):
            if (src_file, sp_idx) in spine_last_chapter:
                continue
            href_val = spine_href.get((src_file, sp_idx), "")
            prev_row = conn.execute(
                "SELECT text, chapter_title, href FROM chunks "
                "WHERE source_file = ? AND href = ? AND spine_index < ? "
                "ORDER BY spine_index DESC, chunk_index DESC LIMIT 25",
                (src_file, href_val, sp_idx),
            ).fetchall()
            for p_text, p_title, p_href in prev_row:
                if normalize_book_title(p_title, p_href) == "Footnotes" or not p_text:
                    continue
                fn_i = p_text.find("\nFootnotes")
                p_scan = p_text[:fn_i] if fn_i > 0 else p_text
                p_headers = [int(m.group(1)) for m in CHAPTER_HEADER_RE.finditer(p_scan)]
                if p_headers:
                    spine_last_chapter[(src_file, sp_idx)] = p_headers[-1]
                    break
            if (src_file, sp_idx) not in spine_last_chapter and href_val:
                any_row = conn.execute(
                    "SELECT text, chapter_title, href FROM chunks "
                    "WHERE source_file = ? AND href = ? "
                    "ORDER BY spine_index ASC, chunk_index ASC LIMIT 25",
                    (src_file, href_val),
                ).fetchall()
                for p_text, p_title, p_href in any_row:
                    if normalize_book_title(p_title, p_href) == "Footnotes" or not p_text:
                        continue
                    fn_i = p_text.find("\nFootnotes")
                    p_scan = p_text[:fn_i] if fn_i > 0 else p_text
                    p_headers = [int(m.group(1)) for m in CHAPTER_HEADER_RE.finditer(p_scan)]
                    if p_headers:
                        spine_last_chapter[(src_file, sp_idx)] = p_headers[0]
                        break
            if (src_file, sp_idx) not in spine_last_chapter:
                book_key = normalize_book_title(spine_href.get((src_file, sp_idx), ""), href_val)
                if not book_key and prior_rows:
                    book_key = normalize_book_title(prior_rows[0][1], prior_rows[0][2])
                if book_key and book_key != "Footnotes":
                    next_rows = conn.execute(
                        "SELECT text, chapter_title, href FROM chunks "
                        "WHERE source_file = ? AND spine_index > ? "
                        "ORDER BY spine_index ASC, chunk_index ASC LIMIT 40",
                        (src_file, sp_idx),
                    ).fetchall()
                    for n_text, n_title, n_href in next_rows:
                        if normalize_book_title(n_title, n_href) != book_key or not n_text:
                            continue
                        fn_i = n_text.find("\nFootnotes")
                        n_scan = n_text[:fn_i] if fn_i > 0 else n_text
                        n_headers = [int(m.group(1)) for m in CHAPTER_HEADER_RE.finditer(n_scan)]
                        if n_headers:
                            spine_last_chapter[(src_file, sp_idx)] = max(1, n_headers[0] - 1)
                            break

        for r in results:
            clean_book = normalize_book_title(r.get("chapter_title"), r.get("href"))
            if clean_book:
                r["chapter_title"] = clean_book
            fallback_ch = None
            src_file = r.get("source_file")
            sp_idx = r.get("spine_index")
            c_idx = r.get("chunk_index")
            if src_file and sp_idx is not None and c_idx is not None:
                chap_map = spine_chapters.get((src_file, sp_idx), {})
                prior_idxs = [k for k in chap_map if k < c_idx]
                if prior_idxs:
                    fallback_ch = chap_map[max(prior_idxs)]
                else:
                    fallback_ch = spine_last_chapter.get((src_file, sp_idx))
            r["citation_span"] = extract_citation_span(
                clean_book,
                r.get("text", ""),
                href=r.get("href"),
                fallback_chapter=fallback_ch,
            )
    finally:
        conn.close()

    if args.json:
        payload = {
            "raw_query": args.query,
            "book_filter": normalized_book,
            "mode_used": mode,
            "fts_query": expr,
            "vector_status": vec_status,
            "rrf_k": args.rrf_k,
            "count": len(results),
            "results": results,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(
        f"Query mode: {mode} | Book: {normalized_book or '<all>'} | "
        f"FTS5: {expr or '<none>'} | Vectors: {vec_status} | hits: {len(results)}\n"
    )
    for i, r in enumerate(results, 1):
        bm25_str = f"{r['bm25_score']:.3f}" if r.get("bm25_score") is not None else "n/a"
        cos_str = f"{r['cos_sim']:.3f}" if r.get("cos_sim") is not None else "n/a"
        cite = r.get("citation_span") or r.get("chapter_title") or r["content_hash"][:12]
        print(
            f"[{i}] {cite} ({r.get('id', 'vec-only')}, "
            f"rrf={r['rrf_score']:.4f}, bm25={bm25_str}, cos={cos_str})"
        )
        if r.get("snippet"):
            print(f"    {r['snippet']}\n")
        else:
            preview = (r.get("text") or "")[:180].replace("\n", " ")
            print(f"    {preview}\n")
    return 0



def _collapse_local_duplicate_runs(text: str, ngram_len: int = 12, max_gap_words: int = 250) -> str:
    """Drop replayed mid-clause/verse runs that appear again within max_gap_words."""
    tokens = list(re.finditer(r"[A-Za-z’']+|[0-9]+|[^\sA-Za-z0-9’']+", text))
    words = [re.sub(r"[^a-z’']", "", m.group(0).lower()) for m in tokens]
    word_positions = [i for i, w in enumerate(words) if w]
    if len(word_positions) < ngram_len * 2:
        return text

    seen_gram_end = {}
    drop_spans = []
    idx = 0
    n_wp = len(word_positions)
    while idx + ngram_len <= n_wp:
        gram = tuple(words[word_positions[k]] for k in range(idx, idx + ngram_len))
        prev_idx = seen_gram_end.get(gram)
        if prev_idx is not None and (idx - prev_idx) <= max_gap_words:
            # Extend the duplicate run as far as consecutive n-grams keep matching
            end_idx = idx + ngram_len
            while end_idx < n_wp:
                cand = tuple(words[word_positions[k]] for k in range(end_idx - ngram_len + 1, end_idx + 1))
                prev_cand = tuple(words[word_positions[k]] for k in range(prev_idx + (end_idx - idx), prev_idx + (end_idx - idx) + 1))
                if cand[-1] == prev_cand[-1]:
                    end_idx += 1
                else:
                    break
            start_char = tokens[word_positions[idx]].start()
            end_char = tokens[word_positions[end_idx - 1]].end()
            drop_spans.append((start_char, end_char))
            idx = end_idx
            continue
        seen_gram_end[gram] = idx
        idx += 1

    if not drop_spans:
        return text
    # Merge overlapping drop spans and splice out
    merged = []
    for s, e in drop_spans:
        if merged and s <= merged[-1][1] + 2:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    out = []
    cursor = 0
    for s, e in merged:
        out.append(text[cursor:s])
        cursor = e
    out.append(text[cursor:])
    return re.sub(r"\s{2,}", " ", "".join(out)).strip()


def lookup_chapter_sections(db_path: Path, book: str, chapter: int) -> dict | None:
    """Deterministic whole-chapter lookup from sections table (excludes footnotes/TOC/crossrefs)."""
    norm_book = normalize_book_title(book, None).lower()
    slug_map = {
        "genesis": "Genesis", "exodus": "Exodus", "leviticus": "Leviticus", "numbers": "Numbers",
        "deuteronomy": "Deuteronomy", "joshua": "Joshua", "judges": "Judges", "ruth": "Ruth",
        "1 samuel": "1-Samuel", "2 samuel": "2-Samuel", "1 kings": "1-Kings", "2 kings": "2-Kings",
        "1 chronicles": "1-Chronicles", "2 chronicles": "2-Chronicles", "ezra": "Ezra",
        "nehemiah": "Nehemiah", "esther": "Esther", "job": "Job", "psalm": "Psalm", "psalms": "Psalm",
        "proverbs": "Proverbs", "ecclesiastes": "Ecclesiastes", "song of solomon": "Song-of-Solomon",
        "isaiah": "Isaiah", "jeremiah": "Jeremiah", "lamentations": "Lamentations", "ezekiel": "Ezekiel",
        "daniel": "Daniel", "hosea": "Hosea", "joel": "Joel", "amos": "Amos", "obadiah": "Obadiah",
        "jonah": "Jonah", "micah": "Micah", "nahum": "Nahum", "habakkuk": "Habakkuk",
        "zephaniah": "Zephaniah", "haggai": "Haggai", "zechariah": "Zechariah", "malachi": "Malachi",
        "matthew": "Matthew", "mark": "Mark", "luke": "Luke", "john": "John", "acts": "Acts",
        "romans": "Romans", "1 corinthians": "1-Corinthians", "2 corinthians": "2-Corinthians",
        "galatians": "Galatians", "ephesians": "Ephesians", "philippians": "Philippians",
        "colossians": "Colossians", "1 thessalonians": "1-Thessalonians", "2 thessalonians": "2-Thessalonians",
        "1 timothy": "1-Timothy", "2 timothy": "2-Timothy", "titus": "Titus", "philemon": "Philemon",
        "hebrews": "Hebrews", "james": "James", "1 peter": "1-Peter", "2 peter": "2-Peter",
        "1 john": "1-John", "2 john": "2-John", "3 john": "3-John", "jude": "Jude", "revelation": "Revelation",
    }
    slug = slug_map.get(norm_book.lower(), book.replace(" ", "-"))

    conn = sqlite3.connect(str(db_path))
    try:
        has_sections = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sections'"
        ).fetchone()
        if not has_sections:
            return None
        rows = conn.execute(
            "SELECT source_file, href, text FROM sections "
            "WHERE href LIKE ? "
            "ORDER BY CASE source_file WHEN 'esv_classic_reference_bible_2.epub' THEN 0 ELSE 1 END, source_file",
            (f"%{slug}%",),
        ).fetchall()
    finally:
        conn.close()

    if norm_book == "psalm":
        label_re = re.compile(rf"\bPSALM\s+{chapter}\b", re.I)
        next_re = re.compile(rf"\bPSALM\s+{chapter + 1}\b", re.I)
    else:
        label_re = re.compile(rf"\b{re.escape(norm_book)}\s+{chapter}\b", re.I)
        next_re = re.compile(rf"\b{re.escape(norm_book)}\s+{chapter + 1}\b", re.I)

    for source_file, href, text in rows:
        m = label_re.search(text)
        if not m:
            continue
        sub = text[m.start():]
        n = next_re.search(sub[len(m.group(0)):])
        if n:
            sub = sub[: len(m.group(0)) + n.start()]
        # Collapse adjacent duplicated verse/clause spans baked into sections rows
        parts = re.split(r'(?=(?:\b\d{1,3}(?=[A-Z])|(?:The Righteous Shall Live by Faith|God’s Wrath on Unrighteousness)))', sub)
        deduped = []
        seen_norms = set()
        for part in parts:
            norm = re.sub(r'\s+', ' ', re.sub(r'\[[0-9]+\]', '', part)).strip().lower()
            if len(norm) >= 45 and norm in seen_norms:
                continue
            if len(norm) >= 45:
                seen_norms.add(norm)
            deduped.append(part)
        sub = ''.join(deduped)
        # Collapse spliced Romans 1:16-18 overlap fragments that still carry a leading clause
        sub = re.sub(
            r'(against all ungodliness and unrighteousness of men,)'
            r'(?:\s+for salvation to everyone who believes,[^\n]*?)?'
            r'(?:\s+God’s Wrath on Unrighteousness\s+18For the wrath of God is revealed from heaven against all ungodliness and unrighteousness of men,)+',
            r'\1',
            sub,
        )
        sub = _collapse_local_duplicate_runs(sub)
        return {
            "book": normalize_book_title(book, href),
            "chapter": chapter,
            "source_file": source_file,
            "href": href,
            "text": sub.strip(),
        }
    return None


if __name__ == "__main__":
    sys.exit(main())
