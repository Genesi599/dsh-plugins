# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 每轮(回答前)检查核心 memory 是否在磁盘上被改动,变了就提醒重读。

Why: memory 是磁盘 .md 文件,会话只在 SessionStart / Read 那一刻把内容拷进 context,
之后磁盘改了 context 不会自动刷新(并行对话 A 改了、B 读不到;见用户 2026-06-24 提问)。
本 hook 按 mtime 比对,检测到核心 memory 变更就注入"重读"提示,补上"读方向"
(已有 memory_update_reminder.py 是"写方向":提醒该不该写;两者不重复)。

只监控核心 memory(SessionStart 必读、一定在 context)。专题 memory 懒加载、没读的变了无所谓,
不监控以免噪音。状态按 session_id 存 tempdir:首轮建 baseline 静默,之后变了才提醒、且每轮把
baseline 推到当前 → 同一改动只提醒一次(自己刚写的也只扰一次)。路径用 expanduser 跨机自适应。
"""
import json
import os
import sys
import tempfile

from paths import MEMORY_DIR

try:  # hook stdin/stdout 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

CORE = ["MEMORY.md", "user_profile.md", "workspace.md", "preferences.md",
        "environment.md", "knowledge_base.md"]


def current_mtimes():
    out = {}
    for name in CORE:
        try:
            out[name] = os.path.getmtime(MEMORY_DIR / name)
        except OSError:
            pass  # 文件缺失就跳过(不让 hook 报错打断回答)
    return out


def state_path(session_id):
    sid = session_id or "nosession"
    safe = "".join(c for c in sid if c.isalnum() or c in "-_")[:64] or "nosession"
    return os.path.join(tempfile.gettempdir(), "claude_mem_freshness_" + safe + ".json")


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)

    cur = current_mtimes()
    if not cur:
        sys.exit(0)  # 读不到 memory 目录(路径不对/没 clone),静默不打扰

    sp = state_path(data.get('session_id'))
    try:
        with open(sp, 'r', encoding='utf-8') as f:
            prev = json.load(f)
    except Exception:
        prev = None

    try:  # 当前 mtime 写成新 baseline(无论首轮还是有变化,都推进)
        with open(sp, 'w', encoding='utf-8') as f:
            json.dump(cur, f)
    except Exception:
        pass

    if prev is None:
        sys.exit(0)  # 首轮:只建 baseline,不提醒(= 会话启动读的版本)

    # 0.5s 容差,避开 mtime 浮点抖动误报
    changed = [n for n, m in cur.items() if n in prev and m > prev[n] + 0.5]
    if not changed:
        sys.exit(0)

    lst = "\n".join("- " + n for n in changed)
    msg = (
        "【记忆已变更 · 重读提示(UserPromptSubmit hook)】检测到以下核心 memory 文件自上次检查后"
        "在磁盘上被改动(可能是其它并行对话改的,或你本会话刚写):\n"
        + lst + "\n"
        "你 context 里的版本可能已过时。**若本轮要用到它们的内容,先重新 Read 一次拿磁盘最新版**;"
        "若是你本会话刚改的、或本轮用不到,可忽略。"
    )
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": msg}
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
