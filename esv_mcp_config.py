from __future__ import annotations

import os
from pathlib import Path
import re

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off", ""}


def _parse_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value in (0, 1):
            return bool(value)
        return None
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in _TRUE_VALUES:
            return True
        if norm in _FALSE_VALUES:
            return False
    return None


def _read_yaml_footnote_flag(config_path: Path | None) -> bool | None:
    if config_path is None or not config_path.is_file():
        return None

    try:
        import yaml  # type: ignore[import-not-found]

        data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            for key in ("ESV_MCP_FOOTNOTES", "esv_mcp_footnotes"):
                if key in data:
                    parsed = _parse_bool(data[key])
                    if parsed is not None:
                        return parsed
    except Exception:
        pass

    key_re = re.compile(r"^\s*(?:ESV_MCP_FOOTNOTES|esv_mcp_footnotes)\s*:\s*(.+?)\s*$")
    for line in config_path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        match = key_re.match(line)
        if match:
            raw = match.group(1).strip().strip("'\"")
            parsed = _parse_bool(raw)
            if parsed is not None:
                return parsed
    return None


def resolve_include_footnotes(
    explicit: bool | None = None,
    *,
    config_path: Path | None = None,
    env: dict[str, str] | None = None,
    default: bool = False,
) -> bool:
    """Resolve ESV_MCP_FOOTNOTES: explicit arg > env > YAML > default."""
    if explicit is not None:
        return bool(explicit)

    environ = os.environ if env is None else env
    raw_env = environ.get("ESV_MCP_FOOTNOTES")
    if raw_env is not None:
        parsed_env = _parse_bool(raw_env)
        if parsed_env is not None:
            return parsed_env

    yaml_val = _read_yaml_footnote_flag(config_path)
    if yaml_val is not None:
        return yaml_val

    return default
