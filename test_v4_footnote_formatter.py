from __future__ import annotations

import sys
import unittest
from pathlib import Path

import os
REPO_DIR = Path(os.environ.get("ESV_REPO_DIR") or Path(__file__).resolve().parent)
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from v4_footnote_formatter import Footnote, format_verses_with_footnotes


class TestV4FootnoteFormatter(unittest.TestCase):
    FOOTER = "Scripture quotations are from the ESV® Bible, copyright © 2001 by Crossway."

    def test_v3_regression_when_footnotes_disabled(self) -> None:
        lines = [
            "<sup>1</sup>In the beginning was the Word. (John 1:1)",
            "<sup>2</sup>All things were made through him. (John 1:3)",
        ]
        notes = [Footnote("a", "Or was with God", 1, 1)]

        out = format_verses_with_footnotes(
            lines,
            notes,
            include_footnotes=False,
            footer=self.FOOTER,
        )

        self.assertNotIn("[Footnotes:", out)
        self.assertNotIn("Unmapped footnotes:", out)
        self.assertIn("[1]In the beginning was the Word. (John 1:1)", out)
        self.assertTrue(out.endswith(self.FOOTER))

    def test_pre_citation_placement_and_multi_note_ordering(self) -> None:
        lines = ["<sup>1</sup>In the beginning was the Word. (John 1:1)"]
        notes = [
            Footnote("b", "Second note by order", 1, 20),
            Footnote("a", "First note by order", 1, 5),
            Footnote("c", "Third note by order", 1, 30),
        ]

        out = format_verses_with_footnotes(
            lines,
            notes,
            include_footnotes=True,
            footer=self.FOOTER,
        )

        expected_segment = (
            "[Footnotes: a: First note by order; b: Second note by order; "
            "c: Third note by order] (John 1:1)"
        )
        self.assertIn(expected_segment, out)

    def test_line_without_citation_appends_footnotes_at_end(self) -> None:
        lines = ["<sup>4</sup>In him was life"]
        notes = [Footnote("a", "Some manuscripts omit", 4, 1)]

        out = format_verses_with_footnotes(lines, notes, include_footnotes=True)

        self.assertEqual(
            out,
            "[4]In him was life [Footnotes: a: Some manuscripts omit]",
        )

    def test_citation_verse_fallback_when_bracket_missing(self) -> None:
        lines = ["The Word became flesh and dwelt among us. (John 1:14)"]
        notes = [Footnote("a", "Greek tabernacled", 14, 1)]

        out = format_verses_with_footnotes(lines, notes, include_footnotes=True)

        self.assertEqual(
            out,
            "The Word became flesh and dwelt among us. [Footnotes: a: Greek tabernacled] (John 1:14)",
        )

    def test_hundred_percent_coverage_across_displayed_verses(self) -> None:
        lines = [
            "<sup>1</sup>Verse one. (Rom 8:1)",
            "<sup>2</sup>Verse two. (Rom 8:2)",
            "<sup>3</sup>Verse three. (Rom 8:3)",
        ]
        notes = [
            Footnote("a", "Note v1-1", 1, 2),
            Footnote("b", "Note v1-2", 1, 1),
            Footnote("c", "Note v2-1", 2, 3),
            Footnote("d", "Note v3-1", 3, 4),
        ]

        out = format_verses_with_footnotes(
            lines,
            notes,
            include_footnotes=True,
            footer=self.FOOTER,
        )

        for note in notes:
            self.assertIn(f"{note.marker}: {note.text}", out)
        self.assertNotIn("Unmapped footnotes:", out)

    def test_unmapped_and_orphaned_notes_above_footer(self) -> None:
        lines = ["<sup>1</sup>Only verse one shown. (John 1:1)"]
        notes = [
            Footnote("a", "Shown on v1", 1, 1),
            Footnote("z", "Missing verse number", None, 4),
            Footnote("x", "Verse not displayed", 99, 2),
        ]

        out = format_verses_with_footnotes(
            lines,
            notes,
            include_footnotes=True,
            footer=self.FOOTER,
        )

        self.assertIn("[Footnotes: a: Shown on v1] (John 1:1)", out)
        unmapped_idx = out.index("Unmapped footnotes:")
        footer_idx = out.index(self.FOOTER)
        self.assertLess(unmapped_idx, footer_idx)

        unmapped_line = out[unmapped_idx:footer_idx]
        self.assertIn("x (v.99: Verse not displayed)", unmapped_line)
        self.assertIn("z (v.?: Missing verse number)", unmapped_line)
        self.assertLess(
            unmapped_line.index("x (v.99:"),
            unmapped_line.index("z (v.?:"),
        )


if __name__ == "__main__":
    unittest.main()
