# -*- coding: utf-8 -*-
"""PreToolUse hook: 拦截「Get-ChildItem -Recurse 全盘找文件」→ 换成索引查询。

Why（2026-11-18 用户实测，数据来自当场基准）：
  同一次「4 个目录找 *.pptx」的搜索：
      Get-ChildItem -Recurse -Include    325.98 秒   （466,506 文件 / 562.5 GB）
      rg --files -g '*.pptx'               1.79 秒   （快 182 倍）
      es.exe（Everything 索引）            0.14 秒   （快约 2300 倍）
  慢的不是磁盘，是 PowerShell：`Get-ChildItem -Recurse` 对每个文件都构造 FileInfo 对象，
  46 万个文件时对象分配开销远超 IO。名字过滤只花 0.021 秒，时间全在"列出全部文件"。

本机能力（已就位，2026-11-18）：
  · Everything 索引：6,108,753 个文件，es.exe 查询 ~140 ms
    C:\\Program Files (x86)\\pcsuite\\drivers\\x64\\Everything\\es.exe
    注意：Everything 主程序（非 -svc）必须在跑，IPC 窗口 EVERYTHING_TASKBAR_NOTIFICATION 才存在
  · ripgrep：C:\\Users\\yh109\\AppData\\Local\\Microsoft\\WinGet\\Links\\rg.exe

推荐的等价写法：
  # 按文件名找（最快，需 Everything 主程序在跑）
  & 'C:\\Program Files (x86)\\pcsuite\\drivers\\x64\\Everything\\es.exe' -path 'D:\\Projects' -regex '关键词.*\\.(pptx|ppt)$'
  # 无 Everything 时（1.79 秒级）
  rg --files 'D:\\Projects' -g '*.pptx' -g '*.ppt' | Select-String '关键词'
  # 只要文件名、不要内容，也可以
  Get-ChildItem <单个小目录> -Filter '*.pptx' -File     # 不带 -Recurse 时是快的

例外（不提醒）：
  · 命令里已经带 -Depth（限定深度）
  · 目标目录是单层小目录（无 -Recurse）
  · 已经在用 rg / es.exe / fd

防抖：同一 cwd 10 分钟内只提醒一次（连续试错时不重复注入）。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

try:  # Windows 下 hook stdin/stdout 可能是 GBK，统一成 UTF-8
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

DEBOUNCE_SEC = 600
LOCK_DIR = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp')

HELP_MSG = """【文件搜索 · 别用 Get-ChildItem -Recurse】

**最快路径（一行，不用记参数）**
  pwsh -NoProfile -File C:\\Users\\yh109\\Documents\\GitHub\\AI-Agent-Hub\\scripts\\ff.ps1 '关键词' -Path <目录> [-Include md,json] [-NameOnly]
  实测：同一条「找含 docsify 的文件」原命令 116.84 秒，ff.ps1 走 rg 1.06 秒 / 走 Everything 157 ms。

实测同一件事（4 个目录找 *.pptx，466,506 个文件 / 562.5 GB）：
  Get-ChildItem -Recurse -Include    325.98 秒   ← 你现在这条就是
  rg --files -g '*.pptx'               1.79 秒   （快 182×）
  es.exe（Everything 索引）            0.14 秒   （快约 2300×，索引 610 万文件）

慢的是 PowerShell 的对象分配，不是磁盘。换成：

  # ① 最快（Everything 索引，需主程序在跑）
  & 'C:\\Program Files (x86)\\pcsuite\\drivers\\x64\\Everything\\es.exe' -path 'D:\\Projects' -regex '关键词.*\\.(pptx|ppt)$'
  # es.exe 参数顺序：选项在前、搜索词在最后；-ext 不支持分号分隔，多类型用 -regex

  # ② 无索引时的退路（秒级；PATH 可能丢，用全路径最稳）
  & 'C:\\Users\\yh109\\AppData\\Local\\Microsoft\\WinGet\\Links\\rg.exe' -l '关键词' 'D:\\Projects' -g '!node_modules' -g '*.pptx'
  # 注：rg 的 PATH 条目 2026-11-19 丢过一次（文件在、Get-Command 找不到），已加回用户 PATH

确实需要全目录遍历时，加 -Depth 限定层级，或先缩小目标目录。
"""

# 命中「递归列文件」的形态
RECURSE_PAT = re.compile(
    r'\b(Get-ChildItem|gci|dir)\b[^\n]*?(-Recurse|-r\b|\s-r\s)',
    re.I,
)
# 已经在用快工具
FAST_PAT = re.compile(r'\b(rg|ripgrep|es\.exe|everything|fd)\b', re.I)
# 已限定深度（放行）
DEPTH_PAT = re.compile(r'-Depth\s+\d+', re.I)


def debounce_path(session: str, cwd: str) -> Path:
    """防抖键 = session + cwd。

    2026-11-19 之前只用 cwd：同一目录下多个会话共用一份 stamp，
    第一个会话收到提示后，其余会话连提示都拿不到（实测 5 个会话在同一目录
    重复跑同一条 116 秒的慢命令，只有最早那个被提醒过）。
    改成 session+cwd 后每个会话各自获得一次提醒。
    """
    raw = '%s|%s' % (session or 'anon', cwd)
    safe = re.sub(r'[^A-Za-z0-9_.-]', '_', raw)[-90:]
    return LOCK_DIR / ('hub_filesearch_' + safe + '.stamp')


def recently_warned(session: str, cwd: str) -> bool:
    p = debounce_path(session, cwd)
    try:
        if p.exists() and time.time() - p.stat().st_mtime < DEBOUNCE_SEC:
            return True
    except Exception:
        pass
    return False


def mark_warned(session: str, cwd: str) -> None:
    try:
        debounce_path(session, cwd).write_text(str(int(time.time())), encoding='utf-8')
    except Exception:
        pass


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    if data.get('hook_event_name') != 'PreToolUse':
        sys.exit(0)

    tool = str(data.get('tool_name') or '')
    if tool.lower() not in ('pwsh', 'bash', 'shell', 'powershell', 'exec', 'run'):
        sys.exit(0)

    ti = data.get('tool_input') or {}
    if isinstance(ti, dict):
        cmd = str(ti.get('command') or ti.get('cmd') or ti.get('script') or '')
    else:
        cmd = str(ti or '')
    if not cmd:
        sys.exit(0)

    if not RECURSE_PAT.search(cmd):
        sys.exit(0)
    if DEPTH_PAT.search(cmd) or FAST_PAT.search(cmd):
        sys.exit(0)

    cwd = str(data.get('cwd') or os.getcwd())
    session = str(data.get('session_id') or 'anon')
    if recently_warned(session, cwd):
        sys.exit(0)
    mark_warned(session, cwd)

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": HELP_MSG,
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()