#!/usr/bin/env python3
"""Scoped negative/positive tests for V3 receipt.v3.json enforcement in guard_esv_response.py."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import os
REPO_DIR = Path(
    os.environ.get("ESV_REPO_DIR")
    or (
        Path(__file__).resolve().parent
        if (Path(__file__).resolve().parent / "outlines_v3.json").exists()
        else Path("/home/tim/ESV")
    )
)
RENDERER = REPO_DIR / "render_esv_v3_view.py"
GUARD = REPO_DIR / "guard_esv_response.py"
OUTLINE = REPO_DIR / "outlines_v3.json"


class GuardV3Tests(unittest.TestCase):
    def _build_fixture(self, td: Path) -> dict[str, Path]:
        sample = {
            "book": "1TI",
            "chapter": 3,
            "verses": [
                {
                    "verse": 1,
                    "anchor": "1TI-3-1",
                    "text": "The saying is trustworthy.",
                    "footnotes": ["Or faithful"],
                },
                {
                    "verse": 2,
                    "anchor": "1TI-3-2",
                    "text": "Therefore an overseer must be above reproach.",
                },
            ],
        }
        paths = {
            "sources": td / "sources.json",
            "outline": td / "outline_copy.json",
            "draft": td / "draft.md",
            "view": td / "view.md",
            "receipt": td / "receipt.v3.json",
        }
        paths["sources"].write_text(json.dumps(sample), encoding="utf-8")
        paths["outline"].write_text(OUTLINE.read_text(encoding="utf-8"), encoding="utf-8")

        subprocess.run(
            [
                "python3",
                str(RENDERER),
                "--sources",
                str(paths["sources"]),
                "--outline",
                str(paths["outline"]),
                "--draft",
                str(paths["draft"]),
                "--view",
                str(paths["view"]),
                "--receipt",
                str(paths["receipt"]),
            ],
            check=True,
        )
        return paths

    def _run_guard(self, paths: dict[str, Path], *, min_anchors: int = 0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "python3",
                str(GUARD),
                str(paths["view"]),
                "--receipt",
                str(paths["receipt"]),
                "--sources",
                str(paths["sources"]),
                "--outline",
                str(paths["outline"]),
                "--draft",
                str(paths["draft"]),
                "--min-anchors",
                str(min_anchors),
                "--allow-fallback-heading",
            ],
            capture_output=True,
            text=True,
        )

    def test_valid_fixture_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            res = self._run_guard(paths)
            self.assertEqual(res.returncode, 0, msg=res.stderr)

    def test_stale_receipt_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            receipt = json.loads(paths["receipt"].read_text(encoding="utf-8"))
            # Simulate a stale receipt from a prior chapter/run that no longer matches view/draft
            receipt["chapter_key"] = "2PE-1"
            receipt["generated_at"] = "2020-01-01T00:00:00+00:00"
            receipt["sha256"]["view"] = "0" * 64
            paths["receipt"].write_text(json.dumps(receipt), encoding="utf-8")

            res = self._run_guard(paths)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("sha256.view", res.stderr)

    def test_hash_drift_on_draft_and_sources_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            paths["draft"].write_text(
                paths["draft"].read_text(encoding="utf-8") + "[1TI-3-1] Altered.\n",
                encoding="utf-8",
            )
            res = self._run_guard(paths)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("sha256.draft", res.stderr)

        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            paths["sources"].write_text(
                paths["sources"].read_text(encoding="utf-8") + "\n",
                encoding="utf-8",
            )
            res = self._run_guard(paths)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("sha256.sources", res.stderr)

    def test_extra_verse_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            receipt = json.loads(paths["receipt"].read_text(encoding="utf-8"))
            receipt["counts"]["draft_anchors"] = receipt["counts"]["source_verses"] + 1
            receipt["verse_ids"].append("1TI-3-99")
            paths["receipt"].write_text(json.dumps(receipt), encoding="utf-8")

            res = self._run_guard(paths)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("draft_anchors", res.stderr)

    def test_footnote_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            view_text = paths["view"].read_text(encoding="utf-8")
            # Drop the footnote block item while keeping the marker in the verse text
            lines = [ln for ln in view_text.splitlines() if not ln.startswith("1. (")]
            paths["view"].write_text("\n".join(lines) + "\n", encoding="utf-8")

            res = self._run_guard(paths)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("footnote mismatch", res.stderr)


    def test_unreceipted_view_anchor_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            paths = self._build_fixture(Path(td))
            view_text = paths["view"].read_text(encoding="utf-8")
            paths["view"].write_text(
                view_text + "\n1. (1TI-3-99) Invented anchor note.\n",
                encoding="utf-8",
            )
            # Re-align view sha256 only if testing pure anchor check; here we verify guard fails closed
            res = self._run_guard(paths)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("unreceipted verse anchors", res.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
