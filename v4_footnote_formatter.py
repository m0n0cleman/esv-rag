from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

_SUP_VERSE_RE = re.compile(r"<sup>(\d{1,3})</sup>")
_CITATION_RE = re.compile(r"\(([^()]*?\d+:\d+(?:[-–]\d+)?)\)\s*$")


@dataclass(frozen=True)
class Footnote:
    marker: str
    text: str
    verse: int | None
    order: int


def normalize_verse_brackets(text: str) -> str:
    """Preserve V3 verse-bracket normalization."""
    return _SUP_VERSE_RE.sub(r"[\1]", text)


def format_verses_with_footnotes(
    lines: Iterable[str],
    footnotes: Iterable[Footnote],
    *,
    include_footnotes: bool = False,
    footer: str | None = None,
) -> str:
    """Render verse lines with V4 pre-citation footnotes and optional footer."""
    normalized_lines = [normalize_verse_brackets(line) for line in lines]

    if not include_footnotes:
        body = "\n".join(normalized_lines)
        return f"{body}\n\n{footer}" if footer else body

    by_verse: dict[int, list[Footnote]] = {}
    unmapped: list[Footnote] = []

    for note in sorted(footnotes, key=lambda fn: fn.order):
        if note.verse is None:
            unmapped.append(note)
        else:
            by_verse.setdefault(note.verse, []).append(note)

    rendered: list[str] = []
    consumed_verses: set[int] = set()
    present_verses: set[int] = set()
    for _line in normalized_lines:
        present_verses.update(int(v) for v in re.findall(r"\[(\d{1,3})\]", _line))

    for line in normalized_lines:
        match = _CITATION_RE.search(line)
        verse_nums = [int(v) for v in re.findall(r"\[(\d{1,3})\]", line)]

        line_notes: list[Footnote] = []
        for v in verse_nums:
            if v in by_verse:
                line_notes.extend(by_verse[v])
                consumed_verses.add(v)

        if not line_notes and match:
            cite_verse_match = re.search(r":(\d+)", match.group(1))
            if cite_verse_match:
                cv = int(cite_verse_match.group(1))
                if cv in by_verse:
                    line_notes.extend(by_verse[cv])
                    consumed_verses.add(cv)

        if line_notes:
            seen = set()
            deduped = []
            for n in line_notes:
                k = (n.order, str(n.marker), n.text)
                if k not in seen:
                    seen.add(k)
                    deduped.append(n)
            line_notes = deduped

        rendered.append(line)

    for v, notes in sorted(by_verse.items()):
        if v not in consumed_verses and v not in present_verses:
            unmapped.extend(notes)

    if unmapped:
        unmapped.sort(key=lambda fn: fn.order)
        orphan_str = "; ".join(
            f"{n.marker} (v.{n.verse if n.verse is not None else '?'}: {n.text})"
            for n in unmapped
        )
        rendered.append(f"Unmapped footnotes: {orphan_str}")

    output = "\n".join(rendered)
    if footer:
        _crossway_re = re.compile(
            r"(?im)^\*?Scripture quotations are from the ESV® Bible.*?Crossway\.\*?\s*$"
        )
        lines_out = output.splitlines()
        kept = [ln for ln in lines_out if not _crossway_re.match(ln.strip())]
        output = "\n".join(kept).rstrip()
        output = f"{output}\n\n{footer}" if output else footer
    return output
