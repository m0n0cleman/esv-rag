#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_BOOKS = ["Genesis", "Exodus", "1 Chronicles", "Psalms", "John", "Romans"]

VERSE_RE_LITERAL = (
    'VERSE_MARKER_RE = re.compile(\n'
    '    r"(?:(?<=^)|(?<=[\\s.;:”\\"\\)]))'
    '(?:\\[\\d+\\]\\s*)?'
    '(\\d{1,3})'
    '(?=\\s+(?:[a-z]\\s+)?(?:[A-Z“\\"\\[][A-Za-z]|[a-z]{2,})|(?:[A-Z“\\"\\[][A-Za-z]|[a-z]{2,}))"\n'
    ')'
)

SPAN_RE = re.compile(
    r"^(?P<book>.+?)\s+(?P<c1>\d+):(?P<v1>\d+)(?:\s*[–-]\s*(?:(?P<c2>\d+):(?P<v2>\d+)|(?P<v2_only>\d+)))?$"
)

# Per-chapter max verse counts for the books most prone to bleed/truncation;
# books absent from a chapter entry fall back to the generic 1..176 guard.
CHAPTER_MAX_VERSES: dict[str, dict[int, int]] = {
    "genesis": {1: 31, 2: 25, 3: 24, 4: 26, 5: 32, 6: 22, 7: 24, 8: 22, 9: 29, 10: 32, 11: 32, 12: 20, 13: 18, 14: 24, 15: 21, 16: 16, 17: 27, 18: 33, 19: 38, 20: 18, 21: 34, 22: 24, 23: 20, 24: 67, 25: 34, 26: 35, 27: 46, 28: 22, 29: 35, 30: 43, 31: 55, 32: 32, 33: 20, 34: 31, 35: 29, 36: 43, 37: 36, 38: 30, 39: 23, 40: 23, 41: 57, 42: 38, 43: 34, 44: 34, 45: 28, 46: 34, 47: 31, 48: 22, 49: 33, 50: 26},
    "exodus": {1: 22, 2: 25, 3: 22, 4: 31, 5: 23, 6: 30, 7: 25, 8: 32, 9: 35, 10: 29, 11: 10, 12: 51, 13: 22, 14: 31, 15: 27, 16: 36, 17: 16, 18: 27, 19: 25, 20: 26, 21: 36, 22: 31, 23: 33, 24: 18, 25: 40, 26: 37, 27: 21, 28: 43, 29: 46, 30: 38, 31: 18, 32: 35, 33: 23, 34: 35, 35: 35, 36: 38, 37: 29, 38: 31, 39: 43, 40: 38},
    "1 chronicles": {1: 54, 2: 55, 3: 24, 4: 43, 5: 26, 6: 81, 7: 40, 8: 40, 9: 44, 10: 14, 11: 47, 12: 40, 13: 14, 14: 17, 15: 29, 16: 43, 17: 27, 18: 17, 19: 19, 20: 8, 21: 30, 22: 19, 23: 32, 24: 31, 25: 31, 26: 32, 27: 34, 28: 21, 29: 30},
    "psalm": {75: 10, 76: 12, 77: 20, 78: 72, 79: 13, 93: 5, 97: 12, 119: 176, 146: 10},
    "john": {1: 51, 2: 25, 3: 36, 4: 54, 5: 47, 6: 71, 7: 53, 8: 59, 9: 41, 10: 42, 11: 57, 12: 50, 13: 38, 14: 31, 15: 27, 16: 33, 17: 26, 18: 40, 19: 42, 20: 31, 21: 25},
    "acts": {24: 27, 25: 27, 26: 32, 27: 44, 28: 31},
    "1 corinthians": {6: 20, 7: 40, 14: 40, 15: 58},
    "hebrews": {9: 28, 10: 39, 11: 40},
    "romans": {1: 32, 2: 29, 3: 31, 4: 25, 5: 21, 6: 23, 7: 25, 8: 39, 9: 33, 10: 21, 11: 36, 12: 21, 13: 14, 14: 23, 15: 33, 16: 27},
}

BOOK_ALIASES = {
    "psalms": "psalm",
    "ps": "psalm",
    "1 chr": "1 chronicles",
    "1 chron": "1 chronicles",
    "gen": "genesis",
    "ex": "exodus",
    "exod": "exodus",
    "jn": "john",
    "rom": "romans",
}


def normalize_book(name: str) -> str:
    key = re.sub(r"\s+", " ", name.strip().lower().rstrip("."))
    return BOOK_ALIASES.get(key, key)


def cmd_patch(args: argparse.Namespace) -> int:
    path = Path(args.script)
    src = path.read_text(encoding="utf-8")
    m_re = re.search(r"^VERSE_MARKER_RE\s*=\s*re\.compile\(.+?\)\s*$", src, re.M | re.S)
    if not m_re:
        print("ERROR: VERSE_MARKER_RE definition not found", file=sys.stderr)
        return 1

    patched = src[: m_re.start()] + VERSE_RE_LITERAL + src[m_re.end() :]

    old_loop_head = "    for m in VERSE_MARKER_RE.finditer(scan_text):\n        pos = m.start()"
    new_loop_head = (
        "    header_spans = [\n"
        "        (hm.start(), hm.end()) for hm in CHAPTER_HEADER_RE.finditer(scan_text)\n"
        "    ]\n"
        "    for m in VERSE_MARKER_RE.finditer(scan_text):\n"
        "        pos = m.start()\n"
        "        if any(s <= pos < e or (s <= m.end() - 1 < e) for s, e in header_spans):\n"
        "            continue"
    )
    if old_loop_head in patched and "header_spans = [" not in patched:
        patched = patched.replace(old_loop_head, new_loop_head, 1)

    old_verse_line = "verse = int(m.group(1))"
    new_verse_line = 'verse = int(re.sub(r"^\\[\\d+\\]\\s*", "", m.group(1)))'
    if old_verse_line in patched:
        patched = patched.replace(old_verse_line, new_verse_line, 1)

    if args.dry_run:
        print(f"[dry-run] would patch {path}")
        return 0

    bak = Path(f"/tmp/query_esv.py.bak.cli.{int(time.time())}")
    bak.write_text(src, encoding="utf-8")
    path.write_text(patched, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "py_compile", str(path)], check=True)
    print(f"backup={bak} patched={path} py_compile=OK")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    combined = []
    for book in args.books:
        proc = subprocess.run(
            [
                args.cli,
                args.query,
                "-n",
                str(args.limit),
                "--exclude-footnotes",
                "--json",
                "--book",
                book,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout)
        for row in payload.get("results", []):
            row.setdefault("_queried_book", book)
            combined.append(row)

    out = Path(args.out)
    out.write_text(
        json.dumps({"books": args.books, "count": len(combined), "results": combined}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"wrote={out} count={len(combined)}")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    data = json.loads(Path(args.dump).read_text(encoding="utf-8"))
    results = data.get("results", [])
    flagged = 0
    for row in results:
        rid = row.get("id")
        span = (row.get("citation_span") or "").strip()
        text = row.get("text") or ""
        meta_book = (row.get("chapter_title") or row.get("book_title") or "").strip()
        reasons = []
        if not span:
            reasons.append("missing citation_span")
        else:
            m = SPAN_RE.match(span)
            if not m:
                reasons.append(f"unparsed span={span!r}")
            else:
                span_book = m.group("book").strip()
                c1 = int(m.group("c1"))
                v1 = int(m.group("v1"))
                c2 = int(m.group("c2") or c1)
                v2 = int(m.group("v2") or m.group("v2_only") or v1)
                if meta_book and normalize_book(meta_book) != normalize_book(span_book):
                    reasons.append(f"book mismatch (meta={meta_book!r} vs span={span_book!r})")
                if c2 < c1:
                    reasons.append(f"inverted chapters ({c1}->{c2})")
                if c1 == c2 and v2 < v1:
                    reasons.append(f"inverted verses ({c1}:{v1}->{v2})")

                book_max = CHAPTER_MAX_VERSES.get(normalize_book(span_book), {})
                max_v1 = book_max.get(c1, 176)
                max_v2 = book_max.get(c2, 176)
                if v1 < 1 or v1 > max_v1:
                    reasons.append(f"v1={v1} outside {span_book} {c1} max ({max_v1})")
                if v2 < 1 or v2 > max_v2:
                    reasons.append(f"v2={v2} outside {span_book} {c2} max ({max_v2})")

                fn_pos = text.find("\nFootnotes")
                if fn_pos == -1:
                    fn_pos = text.find("Footnotes ")
                body = text[:fn_pos] if fn_pos > 0 else text
                note_cut = re.search(
                    r"\b(?:Gen|Ex|Lev|Num|Deut|Josh|Judg|Ruth|1?\s*Sam|1?\s*Kgs|1?\s*Chr|Ezra|Neh|Esth|Job|Ps|Prov|Eccl|Song|Isa|Jer|Lam|Ezek|Dan|Hos|Joel|Amos|Obad|Jonah|Mic|Nah|Hab|Zeph|Hag|Zech|Mal|Matt|Mark|Luke|John|Acts|Rom|1?\s*Cor|Gal|Eph|Phil|Col|1?\s*Thess|1?\s*Tim|Titus|Phlm|Heb|Jas|1?\s*Pet|1?\s*Jn|Jude|Rev)\.?\s+\d+:\d+\s*\[\d+\]",
                    body,
                )
                if note_cut:
                    body = body[: note_cut.start()]
                verse_matches = list(re.finditer(r"(?:^|[\s.;:”\"\)])\d{1,3}(?=\s*[A-Za-z“\"\[])", body))
                last_verse_pos = verse_matches[-1].end() if verse_matches else 0
                # Also treat a trailing section/chapter heading with no following verse text as non-bleed.
                trailing_hdr = re.search(rf"\b{re.escape(span_book)}\s+\d+\s+[^\d]{{0,120}}$", body, re.I)
                if trailing_hdr:
                    last_verse_pos = min(last_verse_pos or len(body), trailing_hdr.start())
                hdr_re = re.compile(rf"\b{re.escape(span_book)}\s+(\d+)\b", re.IGNORECASE)
                hdr_matches = [h for h in hdr_re.finditer(body) if h.start() < last_verse_pos]
                headers = [int(h.group(1)) for h in hdr_matches]
                outside = [h for h in set(headers) if not (c1 <= h <= c2)]
                if outside:
                    reasons.append(f"header outside span (headers={sorted(set(headers))}, outside={outside})")
        if reasons:
            flagged += 1
            print(f"{rid} | span={span!r} | {', '.join(reasons)}")
    print(f"file={args.dump} flagged={flagged} checked={len(results)}")
    return 1 if (args.strict and flagged) else 0


def _load_span_map(path: str) -> dict[str, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {r["id"]: (r.get("citation_span") or "").strip() for r in data.get("results", [])}


def cmd_diff(args: argparse.Namespace) -> int:
    base = _load_span_map(args.baseline)
    cand = _load_span_map(args.candidate)
    ids = sorted(set(base) | set(cand))
    changed = 0
    regressions = 0

    for rid in ids:
        b = base.get(rid)
        c = cand.get(rid)
        if b == c:
            continue
        changed += 1
        marker = "CHG"
        if c is None:
            marker = "DROP"
            regressions += 1
        elif b is None:
            marker = "ADD"
        else:
            bm = SPAN_RE.match(b)
            cm = SPAN_RE.match(c)
            if bm and not cm:
                marker = "REGRESS(unparsed)"
                regressions += 1
            elif bm and cm:
                bc1, bc2 = int(bm.group("c1")), int(bm.group("c2") or bm.group("c1"))
                cc1, cc2 = int(cm.group("c1")), int(cm.group("c2") or cm.group("c1"))
                if cc2 < cc1 or (cc1 == cc2 and int(cm.group("v2") or cm.group("v2_only") or cm.group("v1")) < int(cm.group("v1"))):
                    marker = "REGRESS(inverted)"
                    regressions += 1
                elif (cc2 - cc1) > (bc2 - bc1) + 1:
                    marker = "WIDENED"
        print(f"{marker:18} {rid}: {b!r} -> {c!r}")

    print(
        f"baseline={args.baseline} candidate={args.candidate} "
        f"union={len(ids)} changed={changed} regressions={regressions}"
    )
    return 1 if (args.strict and regressions) else 0


def main() -> int:
    p = argparse.ArgumentParser(description="Patch and verify esv-rag citation spans.")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("patch", help="Patch VERSE_MARKER_RE and header exclusion in query_esv.py")
    sp.add_argument("--script", default=str(Path(__file__).resolve().parent / "query_esv.py"))
    sp.add_argument("--dry-run", action="store_true")

    sc = sub.add_parser("capture", help="Capture fresh JSON dump via query-esv")
    sc.add_argument("--cli", default="query-esv")
    sc.add_argument("--query", default="God OR Lord OR spirit OR law")
    sc.add_argument("--limit", type=int, default=25)
    sc.add_argument("--books", nargs="+", default=DEFAULT_BOOKS)
    sc.add_argument("--out", default="/tmp/all_books_post5.json")

    ss = sub.add_parser("scan", help="Run mismatch scanner with per-chapter max-verse bounds")
    ss.add_argument("dump", nargs="?", default="/tmp/all_books_post6.json")
    ss.add_argument("--strict", action="store_true", help="Exit 1 if any rows are flagged")

    sd = sub.add_parser("diff", help="Compare citation_span values between two dumps")
    sd.add_argument("baseline")
    sd.add_argument("candidate")
    sd.add_argument("--strict", action="store_true", help="Exit 1 if regressions are detected")

    args = p.parse_args()
    if args.cmd == "patch":
        return cmd_patch(args)
    if args.cmd == "capture":
        return cmd_capture(args)
    if args.cmd == "diff":
        return cmd_diff(args)
    return cmd_scan(args)


if __name__ == "__main__":
    raise SystemExit(main())
