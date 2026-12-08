# -*- coding: utf-8 -*-
"""Codex UTF-8 wrapper for image_host_reminder.py."""
from __future__ import annotations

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
    runpy.run_path(str(Path(__file__).with_name("image_host_reminder.py")), run_name="__main__")


if __name__ == "__main__":
    main()
