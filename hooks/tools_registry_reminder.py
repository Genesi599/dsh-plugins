# -*- coding: utf-8 -*-
"""PreToolUse hook：往 `scripts/` 写**新工具脚本**时，提醒登记 `scripts/TOOLS.md`。

Why（2026-11-24~27 一周五次「东西存在但找不到」）：
  ① `chrome-debug-launch` 规则只在 hook 注入文本里，`memory/` grep 0 命中；
  ② 视网膜课题·维基管家「不确定 `board_guard` 在 Book 哪个位置，没擅自套」；
  ③ `matrix_guard` 已入库但没进任何工具清单；
  ④ Stelscala「全局 hook 生效但本线黑板未沉淀」；
  ⑤ `table_guard.py` 四个 repo 都搜不到（我翻了四处才停手，违反 §10）。
 Yat2 定性：这不是偶发，是「工具存放没有约定」。§40 写了「新工具必须登记 TOOLS.md」，
 但**只有规则没有闸门**——所以补这个 hook。

判定：
  · 事件必须是 PreToolUse；
  · 工具是 write/edit 类；
  · 目标路径在 `scripts/` 下、后缀是 .py/.mjs/.ps1（工具脚本）——**且是新建或改名后不存在**；
  · **文件名未出现在 `scripts/TOOLS.md` 里** → 注入提醒；
  · 同一 session + 同一文件 10 分钟内只提醒一次（防抖）。

不拦写入（DSH 的 PreToolUse 只能注入 additionalContext）。
failure-open：任何解析失败一律 exit 0，不干扰正常写入。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOLS_MD = ROOT / "scripts" / "TOOLS.md"
LOCK_DIR = Path(os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))) / "AI-Agent-Hub"
DEBOUNCE_SEC = 600
TOOL_SUFFIXES = {".py", ".mjs", ".js", ".ps1"}


def emit(msg: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": msg,
        }
    }, ensure_ascii=False))
    sys.exit(0)


def debounce(key: str) -> bool:
    """True = 刚提醒过，本次跳过。"""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)[-90:]
    p = LOCK_DIR / ("toolreg_" + safe + ".stamp")
    try:
        if p.exists() and time.time() - p.stat().st_mtime < DEBOUNCE_SEC:
            return True
        p.write_text(str(int(time.time())), encoding="utf-8")
    except Exception:
        pass
    return False


def registered(name: str, text: str) -> bool:
    """TOOLS.md 里是否出现过这个文件名（含 `backtick` 或裸写）。"""
    return name in text


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        sys.exit(0)

    if data.get("hook_event_name") != "PreToolUse":
        sys.exit(0)

    tool = str(data.get("tool_name") or "").lower()
    if tool not in ("write", "edit", "multiedit", "notebookedit", "patch", "apply_patch"):
        sys.exit(0)

    ti = data.get("tool_input") or {}
    if not isinstance(ti, dict):
        sys.exit(0)

    raw = str(ti.get("file_path") or ti.get("path") or ti.get("target_file") or "")
    if not raw:
        sys.exit(0)

    p = Path(raw)
    if p.suffix.lower() not in TOOL_SUFFIXES:
        sys.exit(0)
    if p.parent.name != "scripts":
        sys.exit(0)
    # 只提醒「新工具」：文件已存在说明是改已有工具，不打扰
    if p.exists():
        sys.exit(0)
    if not TOOLS_MD.exists():
        sys.exit(0)

    try:
        text = TOOLS_MD.read_text(encoding="utf-8", errors="replace")
    except Exception:
        sys.exit(0)

    name = p.name
    if registered(name, text):
        sys.exit(0)                      # 已登记，不打扰

    session = str(data.get("session_id") or "anon")
    if debounce("%s|%s" % (session, name)):
        sys.exit(0)

    emit(
        "【§40 · 新工具未登记 TOOLS.md】\n"
        "你正在 `scripts/` 下新建工具脚本 **%s**，但 `scripts/TOOLS.md` 里查不到它。\n"
        "\n**建完立刻补一行**（格式：`工具名` | 路径 | 一句话用途 | 维护者）：\n"
        "```\n| `%s` | `scripts/%s` | <做什么> | <谁维护> |\n```\n"
        "\n**为什么要管**：2026-11-24~27 一周出现**五次**「工具存在但找不到」——"
        "`chrome-debug-launch` 规则只在 hook 注入里、`board_guard` 不知在哪个项目、"
        "`matrix_guard` 没登记、`table_guard` 四个 repo 都搜不到（为此翻了四处才停手）。"
        "**东西存在但入口不明 = 等于不存在。**\n"
        "\n**两条细则**：①路径写**仓库相对路径**（§32：同名文件必须带作用域）；"
        "②登记前 `Test-Path` 核实路径真实存在——**索引写错路径比没有索引更糟**。" % (name, name, name)
    )


if __name__ == "__main__":
    main()