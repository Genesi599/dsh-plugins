#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：创建 goal 时不要显式传 maxGoalRounds，用 DSH 默认 256。

Why（2026-11-25 用户令）
------------------------
用户发现某个 goal 的 `maxGoalRounds` 是 **12**，问「能不能不显式传、就用默认的」。
查源码（app.asar 内 dsh-goal-*）确认：

    static Config = z.object({ defaultMaxGoalRounds: z.number().default(256) });
    maxGoalRounds: resolveMaxGoalRounds(request.maxGoalRounds ?? defaultMaxGoalRounds)

即**默认就是 256**，5 个 profile 都没覆盖。那个 12 是创建时显式传的 —— 显式传的
小值会让 goal 提前 `blocked`（`code: 'round-limit'`），而 resume 是恢复不了的，
只能新建 goal。默认 256 基本不可能撞到，显式传小值纯属自找麻烦。

**为什么用 hook**：DSH 的 PreToolUse 只能注入 additionalContext
（`permissionDecision` / `modifiedToolInput` / `updatedInput` 在 plugin.js 里各 0 次），
**改不了 tool_input**。所以本 hook 的作用是「每轮把规则顶到模型眼前」，
让它在生成 tool_call 时**根本不带这个参数**，而不是去改已经生成的参数。

触发设计（两种事件，双保险）
--------------------------
1. **UserPromptSubmit** —— 每轮注入一次规则（短，不刷屏）：
   只要本轮对话可能涉及 goal，就提醒「不要传 maxGoalRounds」。
   这是**预防**：让模型在决定参数之前就看到。

2. **PreToolUse on create_goal / update_goal** —— 事后兜底：
   如果 tool_input 里**真的带了** maxGoalRounds，且值 ≠ 256，立即提示
   「本次传了 N，建议删掉这个参数」。这是**发现**：抓已经发生的手滑。

两者都只提示、不阻断（DSH hook 也没有阻断能力）。

什么时候**该**传（白名单）
--------------------------
用户明确要求特定轮数时（如「这个 goal 只给 20 轮」），此时显式传是对的。
本 hook 的提示里写明这一点，避免把「永远不传」当成铁律 —— 那样会在用户明确
要求时报错（`edit` 改不掉已创建的 goal，只能新建）。

防抖：同一 session 10 分钟只提示一次（UserPromptSubmit 每轮都会触发，
不防抖会把规则刷满整个对话）。
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

LOCK_DIR = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp')
DEBOUNCE_SEC = 600
DEFAULT_ROUNDS = 256

# 只在“这轮可能在讨论 goal”时才注入 —— 每轮无脑刷会让长对话变得吵。
TRIGGER = (
    'goal', '目标', '轮次', 'maxGoalRounds', 'max_goal_rounds',
    'goal-round', '继续推进', '自动续跑', '自动继续',
)

REMINDER = """【goal 轮次上限：默认 256，不要显式传 maxGoalRounds】

`create_goal` / `update_goal(edit)` 时**省略 `maxGoalRounds`**，让 DSH 用默认值。

依据（源码 app.asar → dsh-goal 服务）：
    static Config = z.object({ defaultMaxGoalRounds: z.number().default(256) });
    maxGoalRounds: resolveMaxGoalRounds(request.maxGoalRounds ?? defaultMaxGoalRounds)

为什么别传小值：到达上限时 goal 直接转 `blocked`（`code: 'round-limit'`），
而 `blocked` **不能 resume**，只能新建 goal —— 显式传 12/20 这种小数字等于
提前给自己挖坑（2026-11-25 实例：两个 goal 分别被传到 12）。

例外：用户**明确要求**某个 goal 只跑 N 轮时才显式传，并在回报里说明。
"""

WARN = """【本次调用带了 maxGoalRounds={value}，建议删掉】

DSH 默认上限就是 **256**（源码 `defaultMaxGoalRounds: z.number().default(256)`），
不传这个参数即可。显式传小值（如 12/20）会让 goal 提前 `blocked`，
而 `blocked` 不能 resume，只能新建 goal。

除非用户明确要求「只给 N 轮」，否则请**去掉 `maxGoalRounds` 字段**重发。"""


def debounce_path(session: str, key: str) -> Path:
    h = hashlib.sha1(('%s|%s' % (session, key)).encode('utf-8')).hexdigest()[:16]
    return LOCK_DIR / ('dsh_goalrounds_%s.lock' % h)


def debounced(session: str, key: str) -> bool:
    """True = 刚提示过，本次跳过。"""
    p = debounce_path(session, key)
    now = time.time()
    try:
        if p.exists() and now - p.stat().st_mtime < DEBOUNCE_SEC:
            return True
        p.write_text(str(now), encoding='utf-8')
    except OSError:
        return False
    return False


def emit(text: str) -> None:
    sys.stdout.write(text)
    sys.stdout.flush()


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    event = str(data.get('hook_event_name') or '')
    session = str(data.get('session_id') or 'unknown')

    if event == 'PreToolUse':
        name = str(data.get('tool_name') or '')
        if name not in ('create_goal', 'update_goal'):
            sys.exit(0)
        ti = data.get('tool_input') or {}
        if 'maxGoalRounds' not in ti and 'max_goal_rounds' not in ti:
            sys.exit(0)                      # 没传：正是我们要的，别打扰
        value = ti.get('maxGoalRounds', ti.get('max_goal_rounds'))
        try:
            if int(value) == DEFAULT_ROUNDS:
                sys.exit(0)                  # 传的就是默认值，无差别
        except (TypeError, ValueError):
            pass
        if debounced(session, 'pre|%s' % value):
            sys.exit(0)
        emit(WARN.format(value=value))
        sys.exit(0)

    # UserPromptSubmit
    prompt = str(data.get('prompt') or '')
    low = prompt.lower()
    if not any(k.lower() in low for k in TRIGGER):
        sys.exit(0)
    if debounced(session, 'ups'):
        sys.exit(0)
    emit(REMINDER)


if __name__ == '__main__':
    main()