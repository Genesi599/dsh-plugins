# -*- coding: utf-8 -*-
"""Codex PostToolUse hook: check edited Claude memory files for bare CR breaks.

Codex exposes apply_patch edits as ``tool_input.command`` (raw patch), not
``tool_input.file_path``. This wrapper keeps the Hermes hook
(bare_cr_check.py) untouched while adding patch-path extraction for Codex.

Bare CR (\\r not followed by \\n) in a memory .md = Windows path backslash
escape break (`\\report` → CR + `eport`). See memory/windows_path_escape_trap.md.
"""
import json
import os
import re
import sys
from pathlib import Path

from paths import MEMORY_DIR

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

PATCH_FILE_RE = re.compile(
    r"^\*\*\* (?:Add File|Update File|Delete File|Move to):\s+(.+?)\s*$",
    re.MULTILINE,
)


def iter_candidate_paths(data):
    tool_input = data.get("tool_input", {}) or {}

    file_path = tool_input.get("file_path")
    if file_path:
        yield str(file_path)

    command = tool_input.get("command")
    if not command:
        return

    for match in PATCH_FILE_RE.finditer(str(command)):
        yield match.group(1).strip()


def resolve_candidate(raw_path, cwd):
    path_text = raw_path.strip().strip('"').strip("'")
    if not path_text:
        return None

    p = Path(path_text)
    if not p.is_absolute():
        p = Path(cwd or os.getcwd()) / p
    try:
        return p.resolve()
    except OSError:
        return None


def is_memory_md(path):
    try:
        path.relative_to(MEMORY_DIR.resolve())
    except (OSError, ValueError):
        return False
    return path.suffix.lower() == ".md"


def check_file(path):
    if not path.exists() or not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except Exception:
        return None

    bare_cr = raw.count(b"\r") - raw.count(b"\r\n")
    if bare_cr <= 0:
        return None

    return (
        f"[bare_cr_check] {path.name} has {bare_cr} bare CR(s) (\\r not followed by \\n) — "
        f"likely a Windows path backslash escape break (e.g. `\\report` became a carriage return). "
        f"Fix with forward slashes / double backslashes, or python bytes replace; verify the "
        f"committed blob afterwards. See memory/windows_path_escape_trap.md."
    )


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        sys.exit(0)  # fail-open

    cwd = data.get("cwd") or os.getcwd()
    seen = set()
    messages = []
    for raw_path in iter_candidate_paths(data):
        path = resolve_candidate(raw_path, cwd)
        if path is None or path in seen:
            continue
        seen.add(path)
        if not is_memory_md(path):
            continue
        msg = check_file(path)
        if msg:
            messages.append(msg)

    if not messages:
        sys.exit(0)

    sys.stderr.write("\n".join(messages) + "\n")
    sys.exit(2)


if __name__ == "__main__":
    main()
