# -*- coding: utf-8 -*-
"""Codex wrapper for fork_prompt_reminder.py."""
import io
import runpy
import sys
from pathlib import Path


def exit_code_from(exc: SystemExit) -> int:
    if exc.code is None:
        return 0
    if isinstance(exc.code, int):
        return exc.code
    return 1


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    raw_input = sys.stdin.read()
    sys.stdin = io.StringIO(raw_input)

    script = Path(__file__).with_name("fork_prompt_reminder.py")
    code = 0
    try:
        runpy.run_path(str(script), run_name="__main__")
    except SystemExit as exc:
        code = exit_code_from(exc)

    sys.exit(code)


if __name__ == "__main__":
    main()
