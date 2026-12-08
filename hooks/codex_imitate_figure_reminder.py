# -*- coding: utf-8 -*-
"""Codex wrapper for imitate_figure_reminder.py.

Codex 与 Claude 用同一套 hook JSON shape;本 wrapper 只规范化 Windows stdio 编码
(codex hook stdout 可能 GBK),再委托同目录的 imitate_figure_reminder.py。
"仿照图 = 找源代码改、不从头重写" 规则对 Codex 同样适用,无需 codex 专属调整。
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
    script = Path(__file__).with_name('imitate_figure_reminder.py')
    try:
        runpy.run_path(str(script), run_name='__main__')
    except SystemExit:
        raise
    except Exception as e:
        print(f"[codex_imitate_figure_reminder] delegate failed: {e}", file=sys.stderr)
        sys.exit(0)


if __name__ == '__main__':
    main()
