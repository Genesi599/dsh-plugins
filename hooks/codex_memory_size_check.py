# -*- coding: utf-8 -*-
"""Codex PostToolUse hook: check edited Claude memory files stay <= 22000 chars.

Codex exposes apply_patch edits to hooks as ``tool_input.command`` (raw patch),
not ``tool_input.file_path``. This wrapper keeps the Claude hook untouched while
adding patch-path extraction for Codex.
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

LIMIT = 22000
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
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None

    n = len(text)
    if n <= LIMIT:
        return None

    return (
        f"[memory_size_check] {path.name} = {n:,} chars,超 {LIMIT} 硬上限 "
        f"({n - LIMIT:,} 字符超额)。Read 工具单页 25k token 会截断 → 后半看不见 = "
        f"记忆未完整加载。CLAUDE.md 硬规则:**立刻拆专题** — 切出独立专题 .md,"
        f"在 MEMORY.md 加索引,原文件留指针。先做拆分再继续下一步。"
    )


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        sys.exit(0)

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
