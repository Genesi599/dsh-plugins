#!/usr/bin/env python
"""Adapt Reasonix hook payloads to the shared Claude-style hook scripts.

Reasonix writes one JSON line to hook stdin with an ``event`` field; the shared
Hub hooks expect Claude/Codex-style ``hook_event_name``. This adapter renames
the event key, normalizes tool names, then runs the target sibling script via
runpy (same pattern as codex_*_reminder.py wrappers).

Usage (in Reasonix settings.json hooks):
    python C:/Users/yh109/Documents/GitHub/AI-Agent-Hub/hooks/reasonix_hook_adapter.py <sibling-script-name>
"""
from __future__ import annotations

import io
import json
import runpy
import sys
from pathlib import Path
from typing import Any

HOOKS_DIR = Path(__file__).resolve().parent

TOOL_MAP = {
    "bash": "Bash",
    "shell": "Bash",
    "terminal": "Bash",
    "patch": "Edit",
    "write_file": "Write",
    "multi_edit": "MultiEdit",
}


def _configure_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _read_payload() -> dict[str, Any]:
    try:
        value = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def to_claude_shape(payload: dict[str, Any]) -> dict[str, Any]:
    """Translate Reasonix payload keys to the shared Claude-style shape."""
    out = dict(payload)
    event = out.get("event")
    if event and "hook_event_name" not in out:
        out["hook_event_name"] = event
    tool_name = out.get("toolName")
    if tool_name and tool_name.lower() in TOOL_MAP:
        out["toolName"] = TOOL_MAP[tool_name.lower()]
    return out


def main() -> None:
    _configure_stdio()
    if len(sys.argv) < 2:
        sys.exit(0)
    script_name = sys.argv[1]
    script = HOOKS_DIR / script_name
    if not script.is_file():
        sys.exit(0)

    payload = to_claude_shape(_read_payload())
    # Re-feed the translated payload to the shared script via StringIO.
    sys.stdin = io.StringIO(json.dumps(payload, ensure_ascii=False))

    code = 0
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        code = int(exc.code or 0)
    sys.exit(code)


if __name__ == "__main__":
    main()
