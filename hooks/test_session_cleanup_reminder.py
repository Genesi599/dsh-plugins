# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 每轮无条件注入"测试对话用完即删"提醒(2026-08-12 用户明确)。

Why: 测试用的对话(验证功能 / 试模型 / 跑探针脚本)测试完留在会话列表里会堆积噪音,
用户在多个 Agent(Hermes / Reasonix / Codex)里都有测试会话;靠自觉会漏,用户要
"每次测试完都记得删",所以无条件每轮注入,命中测试场景时模型必须执行清理。
"""
import json
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

MUTE_KEY = 'test_clean'


def _muted() -> bool:
    """DSH_HOOK_MUTE 里含本 hook 的 key 或 all 时静音（默认不静音）。"""
    import os as _os
    raw = _os.environ.get('DSH_HOOK_MUTE', '')
    if not raw:
        return False
    items = [x.strip().lower() for x in raw.split(',') if x.strip()]
    return 'all' in items or MUTE_KEY in items


MSG = (
    "【测试清理 · 每轮强制】测试用的对话/会话/文件，测完必须清理：\n"
    "- DSH 没有删除会话的 API；标题含「只回复 / 只做一件事 / 测试 / Reply with exactly」的会话，"
    "会在该轮结束（以及 DSH 启动后 15s 补扫）时由 hub-desktop-ui 插件自动归档（从侧栏移除，可恢复）\n"
    "- 所以做测试时把会话标题写成「测试 · …」，让它能被自动清理；不要给测试会话套正式项目前缀\n"
    "- Hermes / Reasonix / Codex 侧：测试会话测完立即删除，正式会话不受影响\n"
    "- 测试产生的临时脚本 / 探针输出 / 测试文件，用完清理或放临时目录，不要 commit 测试残留到仓库\n"
    "- 不确定会话是否测试用途 → 问用户；用户明确说\"测试 / 试一下 / 验证\"就按测试处理"
)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    if _muted():
        sys.exit(0)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}}, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
