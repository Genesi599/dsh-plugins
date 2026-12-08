# -*- coding: utf-8 -*-
"""Codex UTF-8+IO wrapper for memory_route_reminder.py."""
from __future__ import annotations

import io
import runpy
import sys
from pathlib import Path


def _exit_code(exc: SystemExit) -> int:
    if exc.code is None:
        return 0
    return exc.code if isinstance(exc.code, int) else 1


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    raw_input = sys.stdin.read()
    sys.stdin = io.StringIO(raw_input)
    code = 0
    try:
        runpy.run_path(
            str(Path(__file__).with_name("memory_route_reminder.py")),
            run_name="__main__",
        )
    except SystemExit as exc:
        code = _exit_code(exc)
    except Exception:
        code = 1
    raise SystemExit(code)


if __name__ == "__main__":
    main()
