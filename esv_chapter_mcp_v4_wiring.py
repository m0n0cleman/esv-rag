from __future__ import annotations

from pathlib import Path
from typing import Iterable

from esv_mcp_config import resolve_include_footnotes
from v4_footnote_formatter import Footnote, format_verses_with_footnotes


def render_chapter_output(
    lines: Iterable[str],
    footnotes: Iterable[Footnote],
    *,
    explicit_include_footnotes: bool | None = None,
    config_path: Path | None = None,
    footer: str | None = None,
) -> str:
    """Resolve ESV_MCP_FOOTNOTES precedence and format chapter output."""
    include_footnotes = resolve_include_footnotes(
        explicit=explicit_include_footnotes,
        config_path=config_path
        or (Path.home() / ".config" / "esv-mcp" / "config.yaml"),
        default=False,
    )
    return format_verses_with_footnotes(
        lines,
        footnotes,
        include_footnotes=include_footnotes,
        footer=footer,
    )
