#!/usr/bin/env python3
"""Fail-closed CLI guard for ESV responses (v2 log/JSON receipts and v3 manifests)."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

_ANCHOR_RE = re.compile(r"\b[1-3]?[A-Z]{2,3}-\d+-\d+\b")
_SECTION_HEADER_RE = re.compile(r"^#{2,6}\s+\S+", re.MULTILINE)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_v3_receipt(
    data: dict[str, Any],
    *,
    view_path: Path | None,
    view_text: str,
    draft_path: Path | None,
    sources_path: Path | None,
    outline_path: Path | None,
    allow_fallback_heading: bool,
) -> list[str]:
    errors: list[str] = []

    if data.get("schema_version") != "v3":
        errors.append(f"unexpected receipt schema_version: {data.get('schema_version')!r}")

    hashes = data.get("sha256")
    if not isinstance(hashes, dict):
        errors.append("receipt.v3.json missing sha256 object")
        hashes = {}

    if sources_path is not None:
        if not sources_path.exists():
            errors.append(f"sources file not found: {sources_path}")
        elif hashes.get("sources") != _sha256_file(sources_path):
            errors.append("receipt sha256.sources does not match --sources")

    if outline_path is not None:
        if not outline_path.exists():
            errors.append(f"outline file not found: {outline_path}")
        elif hashes.get("outline") != _sha256_file(outline_path):
            errors.append("receipt sha256.outline does not match --outline")

    if draft_path is not None:
        if not draft_path.exists():
            errors.append(f"draft file not found: {draft_path}")
        elif hashes.get("draft") != _sha256_file(draft_path):
            errors.append("receipt sha256.draft does not match --draft")

    if view_path is not None and view_path.exists():
        actual_view_hash = _sha256_file(view_path)
    else:
        actual_view_hash = hashlib.sha256(view_text.encode("utf-8")).hexdigest()
    if hashes.get("view") != actual_view_hash:
        errors.append("receipt sha256.view does not match response/view")

    parity = data.get("parity")
    if not isinstance(parity, dict):
        errors.append("receipt.v3.json missing parity object")
    else:
        if parity.get("anchors_match_sources") is not True:
            errors.append("receipt parity.anchors_match_sources is not true")
        if parity.get("footnote_markers_match_block") is not True:
            errors.append("receipt parity.footnote_markers_match_block is not true")

    counts = data.get("counts")
    if not isinstance(counts, dict):
        errors.append("receipt.v3.json missing counts object")
        counts = {}
    else:
        src_verses = counts.get("source_verses", 0)
        draft_anchors = counts.get("draft_anchors", 0)
        if not isinstance(src_verses, int) or src_verses < 1:
            errors.append("receipt counts.source_verses must be >= 1")
        if draft_anchors != src_verses:
            errors.append(f"receipt draft_anchors ({draft_anchors}) != source_verses ({src_verses})")

    verse_ids = data.get("verse_ids")
    if not isinstance(verse_ids, list) or not verse_ids:
        errors.append("receipt.v3.json missing non-empty verse_ids")
    else:
        if isinstance(counts.get("source_verses"), int) and len(verse_ids) != counts["source_verses"]:
            errors.append("receipt verse_ids length does not match source_verses")
        allowed_anchors = {str(v).strip() for v in verse_ids if str(v).strip()}
        view_anchors = set(_ANCHOR_RE.findall(view_text))
        extra_anchors = sorted(view_anchors - allowed_anchors)
        if extra_anchors:
            errors.append(f"view contains unreceipted verse anchors: {', '.join(extra_anchors)}")

    if data.get("fallback_heading") is True and not allow_fallback_heading:
        errors.append("receipt reports fallback_heading=true (pass --allow-fallback-heading to permit)")

    headers_in_view = len(_SECTION_HEADER_RE.findall(view_text))
    if isinstance(counts.get("view_headers"), int) and counts["view_headers"] != headers_in_view:
        errors.append(f"receipt view_headers ({counts['view_headers']}) != rendered headers ({headers_in_view})")

    footnote_markers = len(re.findall(r"(?<=[A-Za-z0-9'’”\".!?,;:\)\]—–>])<sup>\d+</sup>", view_text))
    footnote_block_items = len(re.findall(r"^\d+\.\s+\(", view_text, re.MULTILINE))
    if isinstance(counts.get("footnotes"), int):
        expected_fn = counts["footnotes"]
        if footnote_markers != expected_fn or footnote_block_items != expected_fn:
            errors.append(
                f"footnote mismatch: receipt={expected_fn}, markers={footnote_markers}, block={footnote_block_items}"
            )

    return errors


def _check_receipt(
    receipt_path: Path | None,
    *,
    view_path: Path | None,
    view_text: str,
    draft_path: Path | None,
    sources_path: Path | None,
    outline_path: Path | None,
    allow_fallback_heading: bool,
) -> list[str]:
    if receipt_path is None:
        return ["missing --receipt"]
    if not receipt_path.exists():
        return [f"receipt not found: {receipt_path}"]

    text = receipt_path.read_text(encoding="utf-8").strip()
    if not text:
        return [f"empty receipt: {receipt_path}"]

    if receipt_path.suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return [f"invalid receipt JSON: {exc}"]
        if not isinstance(data, dict):
            return ["receipt JSON must be an object"]
        if data.get("schema_version") == "v3":
            return _check_v3_receipt(
                data,
                view_path=view_path,
                view_text=view_text,
                draft_path=draft_path,
                sources_path=sources_path,
                outline_path=outline_path,
                allow_fallback_heading=allow_fallback_heading,
            )
        errors: list[str] = []
        if data.get("verified") is not True or data.get("postcheck") != "PASS":
            errors.append("receipt JSON does not indicate verified=true and postcheck=PASS")
        if sources_path is not None and data.get("sources_sha256"):
            actual = _sha256_file(sources_path)
            if data["sources_sha256"] != actual:
                errors.append("receipt sources_sha256 does not match --sources")
        return errors

    if "PASS" not in text or "[postcheck] PASS" not in text:
        errors = ["receipt missing PASS and [postcheck] PASS"]
        return errors
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "response",
        nargs="?",
        type=Path,
        help="Path to ESV response/view Markdown (defaults to stdin)",
    )
    parser.add_argument("--receipt", type=Path, help="Path to receipt (.v3.json, .json, or .log)")
    parser.add_argument("--sources", type=Path, help="Optional sources JSON to verify SHA-256")
    parser.add_argument("--outline", type=Path, help="Optional outlines_v3.json to verify SHA-256")
    parser.add_argument("--draft", type=Path, help="Optional draft.md to verify SHA-256")
    parser.add_argument("--min-anchors", type=int, default=0, help="Minimum verse anchors in view (default: 0)")
    parser.add_argument("--min-headers", type=int, default=1, help="Minimum ##+ section headers required (default: 1)")
    parser.add_argument(
        "--allow-fallback-heading",
        action="store_true",
        help="Allow v3 receipts with fallback_heading=true",
    )
    args = parser.parse_args(argv)

    if args.response is not None:
        if not args.response.exists():
            print(f"[GUARD FAIL] response not found: {args.response}", file=sys.stderr)
            return 1
        body = args.response.read_text(encoding="utf-8")
    else:
        body = sys.stdin.read()

    failures: list[str] = []

    anchors = _ANCHOR_RE.findall(body)
    if len(anchors) < args.min_anchors:
        failures.append(f"anchors {len(anchors)} < {args.min_anchors}")

    headers = _SECTION_HEADER_RE.findall(body)
    if len(headers) < args.min_headers:
        failures.append(f"section headers {len(headers)} < {args.min_headers}")

    failures.extend(
        _check_receipt(
            args.receipt,
            view_path=args.response,
            view_text=body,
            draft_path=args.draft,
            sources_path=args.sources,
            outline_path=args.outline,
            allow_fallback_heading=args.allow_fallback_heading,
        )
    )

    if failures:
        for item in failures:
            print(f"[GUARD FAIL] {item}", file=sys.stderr)
        return 1

    print("[GUARD PASS]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
