# -*- coding: utf-8 -*-
"""Codex wrapper for anti_hallucination_reminder.py.

The shared hook already speaks the Claude hook JSON shape (codex uses the same).
This wrapper only normalizes Windows stdio encoding before delegating; the
"实事求是,不瞎编" rule applies identically to Codex without any codex-specific
clarification.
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
    script = Path(__file__).with_name('anti_hallucination_reminder.py')
    try:
        runpy.run_path(str(script), run_name='__main__')
    except SystemExit:
        raise
    except Exception as e:
        print(f"[codex_anti_hallucination_reminder] delegate failed: {e}", file=sys.stderr)
        sys.exit(0)


if __name__ == '__main__':
    main()
