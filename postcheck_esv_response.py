#!/usr/bin/env python3
"""Post-check ESV drafts for empty source artifacts, ungrounded claims, and verify_citations.py."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

SELF_ATTESTATION_PATTERNS = [
    re.compile(r"\bchecked against (the )?esv source", re.IGNORECASE),
    re.compile(r"\bverified against (the )?(esv|source|index)", re.IGNORECASE),
    re.compile(r"\bconfirmed against (the )?esv", re.IGNORECASE),
]

CHUNK_ID_RE = re.compile(r"\besv_[a-z0-9_]+:\d+:\d+\b", re.IGNORECASE)
PREFIXED_CHUNK_RE = re.compile(
    r"[1-3]?\s?[A-Za-z]+\s+\d+(?::\d+(?:-\d+)?)?\s*\|\s*esv_[a-z0-9_]+:\d+:\d+",
    re.IGNORECASE,
)


def _collect_chapter_refs(path: Path) -> set[str]:
    refs: set[str] = set()
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return refs

    records: list[object] = []
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            records = data.get("results") if isinstance(data.get("results"), list) else [data]
        elif isinstance(data, list):
            records = data
    except json.JSONDecodeError:
        for ln in raw.splitlines():
            if ln.strip():
                try:
                    records.append(json.loads(ln))
                except json.JSONDecodeError:
                    pass

    for rec in records:
        if isinstance(rec, dict):
            for key in ("source_file", "href"):
                val = rec.get(key)
                if isinstance(val, str) and val.strip():
                    refs.add(val.strip())
    return refs


def source_has_records(path: Path) -> tuple[bool, str]:
    if not path.exists():
        return False, f"missing source artifact: {path}"
    raw = path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return False, f"empty source artifact: {path}"

    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            results = data.get("results")
            if isinstance(results, list):
                return (len(results) > 0), f"results count={len(results)}"
            if any(k in data for k in ("text", "book", "chapter")):
                return True, "chapter/section JSON object"
            return False, "JSON envelope has no results or chapter text"
        if isinstance(data, list):
            return (len(data) > 0), f"JSON list count={len(data)}"
        return False, "unsupported JSON root"
    except json.JSONDecodeError:
        lines = [ln for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return False, "empty JSONL"
        for ln in lines:
            try:
                obj = json.loads(ln)
            except json.JSONDecodeError:
                return False, "malformed JSONL line"
            if isinstance(obj, dict):
                return True, f"JSONL lines={len(lines)}"
        return False, "no JSON objects in JSONL"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", required=True, type=Path, help="Candidate assistant response")
    parser.add_argument("--sources", required=True, type=Path, help="Filtered query-esv JSON/JSONL")
    parser.add_argument(
        "--verify-script",
        type=Path,
        default=Path(__file__).resolve().parent / "verify_citations.py",
        help="Path to verify_citations.py",
    )
    parser.add_argument("-d", "--db", type=Path, default=None, help="Optional SQLite DB path for verify_citations.py")
    parser.add_argument("--strict-book", action="store_true")
    parser.add_argument("--strict-quotes", action="store_true")
    parser.add_argument("--strict-ref-format", action="store_true")
    parser.add_argument("--allow-footnotes", action="store_true")
    parser.add_argument("--min-quote-words", type=int, default=None)
    parser.add_argument(
        "--receipt-verified",
        action="store_true",
        help="Set only when a real verifier run passed in this turn",
    )
    parser.add_argument(
        "--skip-verifier",
        action="store_true",
        help="Skip calling verify_citations.py",
    )
    parser.add_argument(
        "--chapter-mode",
        action="store_true",
        help="Verify source_file/href citations from --sources instead of requiring chunk IDs",
    )
    args = parser.parse_args()

    errors: list[str] = []

    if not args.draft.exists():
        print(f"[postcheck] missing draft: {args.draft}", file=sys.stderr)
        return 1

    draft_text = args.draft.read_text(encoding="utf-8", errors="replace")
    ok_src, src_reason = source_has_records(args.sources)
    if not ok_src:
        errors.append(f"ungrounded/empty source artifact ({src_reason})")

    for pat in SELF_ATTESTATION_PATTERNS:
        if pat.search(draft_text) and not (args.receipt_verified and ok_src):
            errors.append(f"ungrounded verification claim matching {pat.pattern!r}")

    for m in CHUNK_ID_RE.finditer(draft_text):
        window = draft_text[max(0, m.start() - 60) : m.end()]
        if not PREFIXED_CHUNK_RE.search(window):
            errors.append(f"unprefixed chunk ID: {m.group(0)}")
            break

    if not errors and args.chapter_mode:
        refs = _collect_chapter_refs(args.sources)
        if not refs:
            errors.append("chapter-mode: no source_file or href found in --sources")
        elif not any(ref in draft_text for ref in refs):
            errors.append("chapter-mode: draft does not cite source_file or href from --sources")
    elif not errors and not args.skip_verifier:
        if not args.verify_script.exists():
            errors.append(f"missing verify_citations.py at {args.verify_script}")
        else:
            cmd = [sys.executable, str(args.verify_script)]
            if args.db:
                cmd += ["-d", str(args.db)]
            if args.allow_footnotes:
                cmd.append("--allow-footnotes")
            if args.strict_book:
                cmd.append("--strict-book")
            if args.strict_quotes:
                cmd.append("--strict-quotes")
            if args.strict_ref_format:
                cmd.append("--strict-ref-format")
            if args.min_quote_words is not None:
                cmd += ["--min-quote-words", str(args.min_quote_words)]
            cmd.append(str(args.draft))

            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.stdout:
                sys.stdout.write(proc.stdout)
            if proc.stderr:
                sys.stderr.write(proc.stderr)
            if proc.returncode != 0:
                errors.append(f"verify_citations.py exited {proc.returncode}")

    if errors:
        for err in errors:
            print(f"[postcheck] FAIL: {err}", file=sys.stderr)
        return 1

    print("[postcheck] PASS", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
