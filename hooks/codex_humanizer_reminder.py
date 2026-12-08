# -*- coding: utf-8 -*-
"""Codex wrapper for humanizer_reminder.py (PreToolUse file-path channel).

Companion to the UserPromptSubmit signal trigger that lives piggyback-style
in codex_memory_update_reminder.py (HUMANIZER_REPORT_NOTE + REPORT_STRONG_SIGNALS).
This wrapper adds the PreToolUse file-path channel so writes to REPORT.md /
sub_reports / *.docx 等真实产出路径也触发 humanizer 提醒,即使用户 prompt
不明说"做报告"。两条叠加(信号 + 路径)最不容易漏触发(2026-06-12 用户)。
"""
import runpy
import sys
from pathlib import Path


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding='utf-8', errors='replace')
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass
    script = Path(__file__).with_name('humanizer_reminder.py')
    try:
        runpy.run_path(str(script), run_name='__main__')
    except SystemExit:
        raise
    except Exception as e:
        print(f"[codex_humanizer_reminder] delegate failed: {e}", file=sys.stderr)
        sys.exit(0)


if __name__ == '__main__':
    main()
