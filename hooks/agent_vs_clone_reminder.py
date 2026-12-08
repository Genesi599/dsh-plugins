# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：区分「项目直属成员 agent」与「我自己开的分身」。

Why（2026-11-22 用户原话）：
「『博士毕业 · 博士事务管家｜心血管转化医学』这不是 agent，这是你负责某个任务的分身，
 临时的，完成就要删掉的，写成 hook，下次避免这种情况」

当时用户说「心血管转化医学 建一个 agent 负责这门课」，我用 taskline_create 建了
带「｜」的子线——那是分身（临时、做完归档），而用户要的是和中马平级、常驻的成员线。

规则：
- 用户说「建个 agent / 加个成员 / 找个人负责 X / 建一条线」= 项目直属常驻成员线
  （board.md「## 成员」里同中马、雨课堂平级，标题形如「<项目> · <成员名>」）
- 我的 taskline_create 因父名硬校验只能建分身（标题「<项目> · <父名>｜<短语>」），
  常驻成员线只有项目管理者能建 → 应把任务书用 agent_message 发给管理者
- 只有确实需要并行执行临时任务时，才开分身
"""

import json
import re
import sys

try:  # hook stdin/stdout 强制 UTF-8（Windows python 默认 GBK）
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

# 命中这些说法 = 用户要「常驻成员」，不是分身
PATTERNS = [
    r'建.{0,4}agent', r'新建.{0,4}agent', r'加.{0,3}agent', r'创建.{0,4}agent',
    r'建.{0,4}成员', r'加.{0,4}成员', r'新.{0,2}成员', r'设.{0,3}成员',
    r'建.{0,4}(一)?条线', r'新开.{0,4}线', r'建.{0,4}一条.{0,4}线',
    r'(找|派)个人负责', r'专人负责', r'专门负责', r'让.{0,6}负责这门', r'负责这门',
    r'像中马那样', r'和(中马|雨课堂)那样',
]
# 这些词出现说明就是要分身/并行，不提示
CLONE_HINTS = ['分身', '并行', '开个临时', 'triage', '分诊']

MSG = (
    "【成员 vs 分身 · 2026-11-22 用户纠正】用户说「建个 agent / 加个成员 / 找人负责 X / 建一条线」"
    "= **项目直属常驻成员线**（board.md「## 成员」里同「中马」「雨课堂」平级，标题形如「<项目> · <成员名>」），"
    "**不是我的分身**。\n"
    "· 分身 = `taskline_create` 建的「<项目> · <我的名字>｜<短语>」，临时执行用，做完必须交交接摘要 + `taskline_archive` 删除。\n"
    "· 常驻成员线：`taskline_create` 的父名硬校验只允许我建自己的分身，**我建不了平级成员线** → "
    "把任务书（职责 / 【验收（用户可见）】/ 已知事实）用 `agent_message` 发给项目管理者（如「博士毕业 · Yat2」）请它建。\n"
    "· 判据：用户要的是「以后长期有人管这件事」→ 成员线；只说「这次并行跑一下」→ 才开分身。\n"
    "· 用户原话：「这不是 agent，这是你负责某个任务的分身，临时的，完成就要删掉的」。"
)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    prompt = str(data.get('prompt') or '')
    if not prompt:
        sys.exit(0)
    if any(h in prompt for h in CLONE_HINTS):
        sys.exit(0)
    low = prompt.lower()
    if not any(re.search(p, low, re.I) for p in PATTERNS):
        sys.exit(0)
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()