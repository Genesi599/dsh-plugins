# -*- coding: utf-8 -*-
"""Codex wrapper for drawing_standards_check.py.

Windows Codex hooks run the command with piped stdout/stderr. Python can choose
the active console code page (often GBK), while the checklist contains Unicode
symbols. Reconfigure streams to UTF-8 before delegating to the shared Claude
hook script.
"""
import runpy
import sys
from pathlib import Path


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    script = Path(__file__).with_name("drawing_standards_check.py")
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
