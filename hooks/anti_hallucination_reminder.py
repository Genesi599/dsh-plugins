# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 每轮无条件注入"实事求是,不要瞎编"提醒(2026-06-12 用户明确)。

Why: 模型回答时容易"听起来合理就写"——编基因名 / 通路 / 路径 / DOI / 数字 / 作者 /
未跑的命令结果 / 未读到的文档内容。靠 memory 提醒不够(信号触发型会漏轮);用户要
"每条消息都提醒",所以这个 hook 无条件每轮注入,token 代价稳定换取防瞎编。
"""
import json
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

MUTE_KEY = 'anti_hall'


def _muted() -> bool:
    """DSH_HOOK_MUTE 里含本 hook 的 key 或 all 时静音（默认不静音）。"""
    import os as _os
    raw = _os.environ.get('DSH_HOOK_MUTE', '')
    if not raw:
        return False
    items = [x.strip().lower() for x in raw.split(',') if x.strip()]
    return 'all' in items or MUTE_KEY in items


MSG = (
    "【实事求是 · 每轮强制】绝不瞎编任何内容:\n"
    "- 不确定的事实先查(Grep / Read / Bash / WebFetch / Zotero / mcp 工具),查不到就明说\"不确定\"或问用户;不要凭印象编基因 / 通路 / 路径 / DOI / 数字 / 作者名 / API 名 / 行号\n"
    "- 引用 memory / 文档要给具体出处(文件:行号 或 commit hash),不要含糊\"按你之前说的\"或\"按现有约定\"\n"
    "- 跑命令 / 调工具的结果以实际输出为准,不要把预期写成结果;输出乱码 / 报错就照实说\n"
    "- 涉及科学结论 / 统计数字 / 命名:要有数据 / 文献支撑,或标「待核 / 待查证」;严禁\"听起来合理就写\"\n"
    "- 不为让回答好看添加未发生的步骤、未读到的信息、未验证的判断"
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
