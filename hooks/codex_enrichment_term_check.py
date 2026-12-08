# -*- coding: utf-8 -*-
"""Codex wrapper for enrichment_term_check.py.

Codex 与 Claude 用同一套 hook JSON shape;本 wrapper 只规范化 Windows stdio 编码
(codex hook stdout 可能 GBK),再委托同目录的 enrichment_term_check.py。
"富集结果展示前审 term 合理性" 规则对 Codex 同样适用,无需 codex 专属调整。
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
    script = Path(__file__).with_name('enrichment_term_check.py')
    try:
        runpy.run_path(str(script), run_name='__main__')
    except SystemExit:
        raise
    except Exception as e:
        print(f"[codex_enrichment_term_check] delegate failed: {e}", file=sys.stderr)
        sys.exit(0)


if __name__ == '__main__':
    main()
