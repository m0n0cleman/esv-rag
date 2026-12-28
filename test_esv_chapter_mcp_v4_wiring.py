from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import os
REPO_DIR = Path(os.environ.get("ESV_REPO_DIR") or Path(__file__).resolve().parent)
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from v4_footnote_formatter import Footnote

try:
    from esv_chapter_mcp_v4_wiring import render_chapter_output as _render
except ImportError:
    from esv_chapter_mcp import _render_esv_v4_response as _render

    def render_chapter_output(
        lines,
        footnotes,
        *,
        explicit_include_footnotes=None,
        config_path=None,
        footer=None,
    ):
        return _render(
            lines,
            footnotes,
            explicit_include_footnotes=explicit_include_footnotes,
            config_path=config_path,
            footer=footer,
        )
else:
    render_chapter_output = _render


class TestEsvChapterMcpV4Wiring(unittest.TestCase):
    LINES = ["<sup>1</sup>In the beginning was the Word. (John 1:1)"]
    NOTES = [Footnote("a", "Or was with God", 1, 1)]
    FOOTER = "ESV Footer"

    def test_precedence_explicit_over_env_over_yaml_over_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("ESV_MCP_FOOTNOTES: true\n", encoding="utf-8")

            # 1. Explicit False beats env=true and YAML=true
            with mock.patch.dict(os.environ, {"ESV_MCP_FOOTNOTES": "true"}, clear=False):
                out = render_chapter_output(
                    self.LINES,
                    self.NOTES,
                    explicit_include_footnotes=False,
                    config_path=cfg,
                    footer=self.FOOTER,
                )
                self.assertNotIn("[Footnotes:", out)

            # 2. Env false beats YAML=true when explicit is None
            with mock.patch.dict(os.environ, {"ESV_MCP_FOOTNOTES": "false"}, clear=False):
                out = render_chapter_output(
                    self.LINES,
                    self.NOTES,
                    explicit_include_footnotes=None,
                    config_path=cfg,
                    footer=self.FOOTER,
                )
                self.assertNotIn("[Footnotes:", out)

            # 3. YAML true beats default when explicit is None and env is unset
            env_without_flag = {k: v for k, v in os.environ.items() if k != "ESV_MCP_FOOTNOTES"}
            with mock.patch.dict(os.environ, env_without_flag, clear=True):
                out = render_chapter_output(
                    self.LINES,
                    self.NOTES,
                    explicit_include_footnotes=None,
                    config_path=cfg,
                    footer=self.FOOTER,
                )
                self.assertIn("[Footnotes: a: Or was with God] (John 1:1)", out)

                # 4. Missing YAML falls back to default False
                out_default = render_chapter_output(
                    self.LINES,
                    self.NOTES,
                    explicit_include_footnotes=None,
                    config_path=Path(tmp) / "missing.yaml",
                    footer=self.FOOTER,
                )
                self.assertNotIn("[Footnotes:", out_default)


if __name__ == "__main__":
    unittest.main()
