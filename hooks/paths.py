# -*- coding: utf-8 -*-
"""Shared paths for AI-Agent-Hub hooks."""
import os
from pathlib import Path


HOME = Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or "~").expanduser()
HUB_ROOT = HOME / "Documents" / "GitHub" / "AI-Agent-Hub"
MEMORY_DIR = HUB_ROOT / "memory"
SKILLS_DIR = HUB_ROOT / "skills"
HOOKS_DIR = HUB_ROOT / "hooks"

