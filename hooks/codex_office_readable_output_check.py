# -*- coding: utf-8 -*-
"""Codex wrapper for office_readable_output_check.py（PreToolUse 通道）。

与 humanizer / drawing 系列同一模式：本体 hook 负责判定与文案，wrapper 只做
UTF-8 兜底 + runpy 委派，便于在 hooks.json 里按 codex_ 前缀统一注册。
2026-11-12 用户令：Excel 等给人看的文件必须自动换行、不要散文笔记体、不要用
Excel COM 导 PDF 验证（会挂起），把这些固化成机械提醒。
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
    script = Path(__file__).with_name('office_readable_output_check.py')
    try:
        runpy.run_path(str(script), run_name='__main__')
    except SystemExit:
        raise
    except Exception as e:
        print(f"[codex_office_readable_output_check] delegate failed: {e}", file=sys.stderr)
        sys.exit(0)


if __name__ == '__main__':
    main()