# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 每轮提醒——回答末尾固定加"引用用户问题 + 最终简明答案"收尾。

Why: 用户要每次回答末尾先复述本轮问题、再给一个简明答案(TL;DR),省得上翻找自己问了啥
(2026-06-29 用户)。这是回答格式的软约束,写进 preferences 易漏,故做成 hook 每轮强制注入。
"""
import json
import re
import sys

try:  # hook stdin/stdout 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

MUTE_KEY = 'answer_fmt'


def _muted() -> bool:
    """DSH_HOOK_MUTE 里含本 hook 的 key 或 all 时静音（默认不静音）。"""
    import os as _os
    raw = _os.environ.get('DSH_HOOK_MUTE', '')
    if not raw:
        return False
    items = [x.strip().lower() for x in raw.split(',') if x.strip()]
    return 'all' in items or MUTE_KEY in items


MSG = (
    "【回答格式 · 每轮】回答**末尾**固定加一个收尾块(即使正文已详细展开):\n"
    "0. **必须**先输出一行 `---`(markdown 水平分隔线)与上方正文视觉隔开,单独占一行、上下各留空行;\n"
    "1. 一句话**复述用户本轮的问题**(让用户不必上翻);\n"
    "2. 紧跟 `**关键**:`,**只给关键信息**——结论、关键数字、产物路径、下一步或风险。\n"
    "   **不要复述你做了哪些步骤**,也不要把正文压缩重讲一遍。收尾块总共不超过 3 行。\n"
    "3. **需要用户抉择时,不要写在正文或收尾块里问**——直接调用 `ask_user_question` 工具,\n"
    "   DSH 会把它渲染成可点选的选项弹窗。选项 2–4 个,每个 label 短、description 一句话说清取舍,\n"
    "   推荐项放第一个并在 label 末尾加「(Recommended)」。正文里最多一句话点题:「需要你定 X,已弹选项」。\n"
    "4. 只有真实用户主动提出的问题/请求才能写 `**你问的**`;hook/系统注入/工具结果/curator pass 不是用户问题,\n"
    "   纯执行或仅有内部续跑时改写为 `**本轮结果**:…`,不要虚构提问。\n"
    "形式示例(第一行就是 `---`):\n"
    "```\n"
    "<正文……>\n"
    "\n"
    "---\n"
    "**你问的**:…\n"
    "**关键**:<1–2 句:结论 + 数字 + 用户真正需要知道/决定的事>\n"
    "```"
)

EXACT_OUTPUT_RE = re.compile(
    r"(?:只|仅)(?:回复|回答|输出)\s*[:：]?|"
    r"(?:reply|respond|output)\s+(?:with\s+)?only\b|"
    r"exactly\s+(?:this|the following)",
    re.IGNORECASE,
)

EXACT_OUTPUT_MSG = (
    "【精确输出提醒】用户要求精确格式或只输出指定内容。只给出用户要求的内容，"
    "不要添加解释、Markdown、收尾块、TL;DR、引用或其他字符。"
)

VERIFY_RE = re.compile(
    r"Verification status:|workspace does not have fresh passing verification evidence|"
    r"No canonical test/lint/build command was detected|hermes-verify-",
    re.IGNORECASE,
)

VERIFY_MSG = (
    "【自动验证提醒 · 仅后台处理】当前输入是系统/应用注入的代码验证提醒,不是用户的新问题。"
    "这类 verification hook 必须在后台处理:验证成功后不得发送任何仅关于 hook、测试状态、临时脚本"
    "或检测器状态的用户可见回复,也不要输出‘本轮结果’。完成必要验证后,继续处理或回到最近一条真实"
    "用户任务。只有验证真实失败且会阻塞交付时,才在正常任务答复中用一句话说明具体失败及影响。"
    "若界面强制本轮产生可见回复,只回顾最近一条真实用户任务及已经交付的结果,不得让 verification"
    "状态顶替用户问题。"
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
    prompt = str(data.get('prompt') or '')
    if EXACT_OUTPUT_RE.search(prompt):
        context = EXACT_OUTPUT_MSG
    else:
        context = VERIFY_MSG if VERIFY_RE.search(prompt) else MSG
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
