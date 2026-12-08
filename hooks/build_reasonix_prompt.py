#!/usr/bin/env python
"""Build a Reasonix system-prompt appendix from the shared Hub reminder rules.

The Hub hooks are Claude/Codex-shaped (UserPromptSubmit stdout injection);
Reasonix does not inject UserPromptSubmit stdout, so the static rule text is
folded into the agent system prompt instead. Run:

    python build_reasonix_prompt.py > C:/Users/yh109/AppData/Roaming/reasonix/global-workspace/SYSTEM_PROMPT.md

and point [agent] system_prompt_file at that file.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding='utf-8')  # Windows 重定向默认 GBK,强制 UTF-8
except Exception:
    pass

HOOKS_DIR = Path(__file__).resolve().parent
RULES = [
    "answer_format_reminder.py",
    "url_format_reminder.py",
    "anti_hallucination_reminder.py",
    "zotero_first_reminder.py",
    "humanizer_reminder.py",
    "memory_update_reminder.py",
    "figure_split_reminder.py",
    "drawing_standards_check.py",
    "report_navigation_reminder.py",
    "test_session_cleanup_reminder.py",
]

HEADER = (
    "# Reasonix rules（Hermes 共享规则）\n"
    "\n"
    "以下规则由 Hermes AI-Agent-Hub 的 reminder hooks 汇总而来，"
    "在 Reasonix 中以 system prompt 形式常驻。\n"
)


def extract_msg(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
    except Exception:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for tgt in node.targets:
            if not (isinstance(tgt, ast.Name) and tgt.id in ("MSG", "msg")):
                continue
            try:
                value = ast.literal_eval(node.value)
            except Exception:
                continue
            if isinstance(value, tuple):
                value = "".join(str(v) for v in value)
            if isinstance(value, str) and value.strip():
                return value
    return None


def main() -> None:
    parts = [HEADER]
    for name in RULES:
        path = HOOKS_DIR / name
        if not path.exists():
            continue
        msg = extract_msg(path)
        if not msg:
            continue
        parts.append(f"\n## 规则：{name[:-3]}\n\n{msg}\n")
    sys.stdout.write("\n".join(parts))


if __name__ == "__main__":
    main()
