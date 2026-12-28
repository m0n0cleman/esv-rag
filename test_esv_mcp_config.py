from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import os
REPO_DIR = Path(os.environ.get("ESV_REPO_DIR") or Path(__file__).resolve().parent)
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from esv_mcp_config import resolve_include_footnotes


class TestEsvMcpConfig(unittest.TestCase):
    def test_precedence_explicit_over_env_over_yaml_over_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("ESV_MCP_FOOTNOTES: true\n", encoding="utf-8")

            self.assertFalse(
                resolve_include_footnotes(False, config_path=cfg, env={"ESV_MCP_FOOTNOTES": "true"})
            )
            self.assertFalse(
                resolve_include_footnotes(None, config_path=cfg, env={"ESV_MCP_FOOTNOTES": "false"})
            )
            self.assertTrue(
                resolve_include_footnotes(None, config_path=cfg, env={})
            )
            self.assertFalse(
                resolve_include_footnotes(None, config_path=Path(tmp) / "missing.yaml", env={})
            )


if __name__ == "__main__":
    unittest.main()
