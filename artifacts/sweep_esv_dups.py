#!/usr/bin/env python3
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BOOKS_66 = [
    ("Genesis", 50), ("Exodus", 40), ("Leviticus", 27), ("Numbers", 36), ("Deuteronomy", 34),
    ("Joshua", 24), ("Judges", 21), ("Ruth", 4), ("1 Samuel", 31), ("2 Samuel", 24),
    ("1 Kings", 22), ("2 Kings", 25), ("1 Chronicles", 29), ("2 Chronicles", 36), ("Ezra", 10),
    ("Nehemiah", 13), ("Esther", 10), ("Job", 42), ("Psalm", 150), ("Proverbs", 31),
    ("Ecclesiastes", 12), ("Song of Solomon", 8), ("Isaiah", 66), ("Jeremiah", 52),
    ("Lamentations", 5), ("Ezekiel", 48), ("Daniel", 12), ("Hosea", 14), ("Joel", 3),
    ("Amos", 9), ("Obadiah", 1), ("Jonah", 4), ("Micah", 7), ("Nahum", 3), ("Habakkuk", 3),
    ("Zephaniah", 3), ("Haggai", 2), ("Zechariah", 14), ("Malachi", 4), ("Matthew", 28),
    ("Mark", 16), ("Luke", 24), ("John", 21), ("Acts", 28), ("Romans", 16),
    ("1 Corinthians", 16), ("2 Corinthians", 13), ("Galatians", 6), ("Ephesians", 6),
    ("Philippians", 4), ("Colossians", 4), ("1 Thessalonians", 5), ("2 Thessalonians", 3),
    ("1 Timothy", 6), ("2 Timothy", 4), ("Titus", 3), ("Philemon", 1), ("Hebrews", 13),
    ("James", 5), ("1 Peter", 5), ("2 Peter", 3), ("1 John", 5), ("2 John", 1), ("3 John", 1),
    ("Jude", 1), ("Revelation", 22),
]

DEFAULT_KNOWN_REPETITIVE = {
    "numbers 7",
    "numbers 29",
    "leviticus 4",
    "ezekiel 18",
    "numbers 1",
    "ezekiel 20",
}

WORD_RE = re.compile(r"[a-z’']+")


def near_dup_15_count(text: str, max_gap: int = 250) -> int:
    words = WORD_RE.findall(text.lower())
    if len(words) < 15:
        return 0
    seen: dict[tuple[str, ...], int] = {}
    dups = 0
    for i in range(len(words) - 14):
        gram = tuple(words[i : i + 15])
        prev = seen.get(gram)
        if prev is not None and (i - prev) < max_gap:
            dups += 1
        seen[gram] = i
    return dups


def parse_allowlist(raw_items: list[str] | None) -> set[str]:
    if raw_items is None:
        return set(DEFAULT_KNOWN_REPETITIVE)
    allowed: set[str] = set()
    for item in raw_items:
        if item.startswith("@"):
            path = Path(item[1:])
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.split("#", 1)[0].strip()
                if line:
                    allowed.add(line.lower())
            continue
        for part in item.split(","):
            part = part.strip().lower()
            if part:
                allowed.add(part)
    return allowed


def main() -> int:
    ap = argparse.ArgumentParser(description="Sweep all 66 ESV books via query-esv for near_dup_15.")
    ap.add_argument("--cli", default="query-esv", help="Path or name of query-esv executable")
    ap.add_argument("--db", default=str(Path(__file__).resolve().parents[1] / "esv_rag.sqlite"), help="SQLite DB path if supported")
    ap.add_argument("--threshold", type=int, default=5, help="Flag chapters with near_dup_15 > THRESHOLD")
    ap.add_argument("--max-gap", type=int, default=250, help="Token distance window for near-duplicate check")
    ap.add_argument("--timeout", type=float, default=15.0, help="Per-chapter subprocess timeout in seconds")
    ap.add_argument("--report", type=Path, default=None, help="Optional JSONL output path for all results")
    ap.add_argument(
        "--known-repetitive",
        action="append",
        default=None,
        help=(
            "Comma-separated specs, repeated flag, or @file of allowed repetitive chapters "
            "(defaults to the 6 verified OT repetition chapters; pass '' to disable)"
        ),
    )
    ap.add_argument("--allow-misses", action="store_true", help="Do not exit non-zero on lookup misses")
    args = ap.parse_args()

    allowed = parse_allowlist(args.known_repetitive)
    unexpected = []
    allowed_hits = []
    misses = []
    total_chapters = 0

    report_fh = args.report.open("w", encoding="utf-8") if args.report else None
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            for book, chapters in BOOKS_66:
                for ch in range(1, chapters + 1):
                    total_chapters += 1
                    spec = f"{book} {ch}"
                    out_file = tmp_path / "out.json"
                    err_file = tmp_path / "err.txt"
                    cmd = [args.cli, "--book", book, "--chapter", str(ch), "--json", spec]
                    try:
                        with out_file.open("w", encoding="utf-8") as fout, err_file.open("w", encoding="utf-8") as ferr:
                            proc = subprocess.run(cmd, stdout=fout, stderr=ferr, text=True, timeout=args.timeout)
                    except subprocess.TimeoutExpired:
                        misses.append((spec, "timeout"))
                        continue

                    err_txt = err_file.read_text(encoding="utf-8", errors="replace").strip()
                    if proc.returncode != 0:
                        misses.append((spec, f"rc={proc.returncode}: {err_txt[:140]}"))
                        continue

                    try:
                        payload = json.loads(out_file.read_text(encoding="utf-8"))
                    except Exception as exc:
                        misses.append((spec, f"bad-json: {exc}"))
                        continue

                    text = payload.get("text") or ""
                    src = payload.get("source_file") or ""
                    href = payload.get("href") or ""
                    dups = near_dup_15_count(text, max_gap=args.max_gap)
                    is_allowed = spec.lower() in allowed

                    rec = {
                        "spec": spec,
                        "book": book,
                        "chapter": ch,
                        "source_file": src,
                        "href": href,
                        "len": len(text),
                        "near_dup_15": dups,
                        "known_repetitive": is_allowed,
                    }
                    if report_fh:
                        report_fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

                    if dups > args.threshold:
                        if is_allowed:
                            allowed_hits.append(rec)
                            print(f"ALLOW {spec:20s} near_dup_15={dups:4d} len={len(text):5d} src={src}")
                        else:
                            unexpected.append(rec)
                            print(f"FAIL  {spec:20s} near_dup_15={dups:4d} len={len(text):5d} src={src}")
    finally:
        if report_fh:
            report_fh.close()

    print(f"\nSwept {total_chapters} chapters across 66 books.")
    print(f"Allowed repetitive spikes: {len(allowed_hits)}")
    print(f"Unexpected spikes (near_dup_15 > {args.threshold}): {len(unexpected)}")
    print(f"Misses / errors: {len(misses)}")
    for spec, reason in misses[:25]:
        print(f"MISS  {spec:20s} {reason}")
    if len(misses) > 25:
        print(f"... and {len(misses) - 25} more misses")

    if unexpected:
        return 1
    if misses and not args.allow_misses:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
