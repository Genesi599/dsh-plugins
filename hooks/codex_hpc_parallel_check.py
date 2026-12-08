# -*- coding: utf-8 -*-
"""UTF-8 Codex wrapper for the shared live PBS preflight hook."""
import runpy
import sys
from pathlib import Path


try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

runpy.run_path(str(Path(__file__).with_name("hpc_parallel_check.py")), run_name="__main__")
