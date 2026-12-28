#!/usr/bin/env python3
"""Render ESV V3 verifier draft.md, print view.md, and receipt.v3.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from esv_books import normalize_chapter_key
from migrate_outlines_v3 import resolve_chapter_outline

_ANCHOR_RE = re.compile(r"\b([1-3]?[A-Z]{2,3}-\d+-\d+)\b")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_verses(sources_payload: Any, chapter_key: str) -> list[dict[str, Any]]:
    if isinstance(sources_payload, dict):
        raw_verses = sources_payload.get("verses") or sources_payload.get("results") or []
    elif isinstance(sources_payload, list):
        raw_verses = sources_payload
    else:
        raise ValueError("sources JSON must be an object or list")

    verses: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_verses, start=1):
        if not isinstance(item, dict):
            continue
        verse_num = int(item.get("verse") or item.get("verse_num") or idx)
        anchor = str(item.get("anchor") or item.get("id") or f"{chapter_key}-{verse_num}").strip()
        text = str(item.get("text") or item.get("content") or "").strip()
        if not text:
            raise ValueError(f"Missing text for verse {anchor}")
        footnotes = item.get("footnotes") or item.get("notes") or []
        if isinstance(footnotes, str):
            footnotes = [footnotes] if footnotes.strip() else []
        clean_notes = [str(n).strip() for n in footnotes if str(n).strip()]
        verses.append(
            {
                "verse": verse_num,
                "anchor": anchor,
                "text": text,
                "footnotes": clean_notes,
            }
        )

    verses.sort(key=lambda v: v["verse"])
    if not verses:
        raise ValueError("No verses found in sources JSON")
    return verses


def _extract_address_tail(sources_payload: Any) -> str | None:
    if not isinstance(sources_payload, dict):
        return None
    tail = sources_payload.get("address_tail") or sources_payload.get("subscription")
    if isinstance(tail, str) and tail.strip():
        return tail.strip()
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--outline", type=Path, required=True)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--view", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, help="Output path for receipt.v3.json")
    parser.add_argument("--book", default="", help="Optional book override if not in sources JSON")
    parser.add_argument("--chapter", type=int, default=0, help="Optional chapter override if not in sources JSON")
    parser.add_argument("--chapter-key", default="", help="Optional explicit chapter key")
    args = parser.parse_args()

    sources_bytes = args.sources.read_bytes()
    sources_payload = json.loads(sources_bytes.decode("utf-8"))

    book = args.book or (sources_payload.get("book") if isinstance(sources_payload, dict) else "")
    chapter = args.chapter or (sources_payload.get("chapter") if isinstance(sources_payload, dict) else 0)
    chapter_key = normalize_chapter_key(book or "UNK", chapter or 0, args.chapter_key or None)

    outline_bytes = args.outline.read_bytes()
    outlines = json.loads(outline_bytes.decode("utf-8"))
    outline_meta = resolve_chapter_outline(outlines, chapter_key)

    verses = _load_verses(sources_payload, chapter_key)

    # 1. Verifier draft: strictly source-bound anchors + text (no headings/footnotes/tails)
    draft_lines = [f"[{v['anchor']}] {v['text']}" for v in verses]
    draft_bytes = ("\n".join(draft_lines) + "\n").encode("utf-8")
    args.draft.write_bytes(draft_bytes)

    # 2. Print view: pericope headings, superscript verse numbers, source-backed footnotes
    sections: dict[int, str] = outline_meta["sections"]
    view_lines: list[str] = [f"## {outline_meta['title']}"]

    footnote_entries: list[str] = []
    footnote_counter = 0
    current_para: list[str] = []

    for v in verses:
        v_num = v["verse"]
        if v_num in sections:
            if current_para:
                view_lines.append(" ".join(current_para))
                current_para = []
            view_lines.append(f"### {sections[v_num]}")

        markers = ""
        for note in v["footnotes"]:
            footnote_counter += 1
            markers += f"<sup>{footnote_counter}</sup>"
            footnote_entries.append(f"{footnote_counter}. ({v['anchor']}) {note}")

        current_para.append(f"<sup>{v_num}</sup>{v['text']}{markers}")

    if current_para:
        view_lines.append(" ".join(current_para))

    if footnote_entries:
        view_lines.append("")
        view_lines.append("### Footnotes")
        view_lines.extend(footnote_entries)

    address_tail = _extract_address_tail(sources_payload)
    if address_tail:
        view_lines.extend(["", f"*{address_tail}*"])

    view_bytes = ("\n".join(view_lines) + "\n").encode("utf-8")
    args.view.write_bytes(view_bytes)

    # 3. Receipt V3 with SHA-256 digests and parity metadata
    receipt_path = args.receipt or args.view.with_name("receipt.v3.json")
    source_anchors = [v["anchor"] for v in verses]
    draft_anchors = _ANCHOR_RE.findall(draft_bytes.decode("utf-8"))
    header_count = sum(1 for line in view_lines if re.match(r"^#{2,6}\s+\S+", line))

    receipt = {
        "schema_version": "v3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "chapter_key": chapter_key,
        "heading_source": outline_meta["heading_source"],
        "fallback_heading": outline_meta["fallback"],
        "sha256": {
            "sources": _sha256_bytes(sources_bytes),
            "outline": _sha256_bytes(outline_bytes),
            "draft": _sha256_bytes(draft_bytes),
            "view": _sha256_bytes(view_bytes),
        },
        "counts": {
            "source_verses": len(verses),
            "draft_anchors": len(draft_anchors),
            "view_headers": header_count,
            "footnotes": footnote_counter,
        },
        "verse_ids": source_anchors,
        "parity": {
            "anchors_match_sources": source_anchors == draft_anchors,
            "footnote_markers_match_block": len(footnote_entries) == footnote_counter,
        },
    }
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
