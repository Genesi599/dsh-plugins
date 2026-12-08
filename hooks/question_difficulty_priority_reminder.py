# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：出题时**难度优先**（难度直接挂钩奖励）。

用户令 2026-11-17：「以后出题优先保证难度，因为题目难度直接跟奖励挂钩，写成 hook」。

触发条件（命中任一）：
- 提示词出现出题/命题相关词（出题、命题、题面、任务问题、任务价值、判分器、评分器、
  难度、返修、质检、题目设计、engineering.md、verify.py …）；
- 或 cwd 落在出题工作目录（含 TB-Science / sc-pseudorep / bulk-id-audit）。

为什么条件触发：这条规则只在出题场景有意义；日常/开发会话每轮注入是浪费 context。

输入：stdin JSON {hook_event_name, prompt, cwd}
输出：additionalContext（仅命中时）
"""
from __future__ import annotations

import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# 出题动作词
ACTION = (
    r"(?:出题|命题|选题|改题|返修|题目设计|题面|任务问题|任务价值|交付合同|交付物|"
    r"判分器|评分器|判定规则|判据|判分|verify\.py|engineering\.md|task_question|"
    r"难度|难度分档|难度评估|质检|申诉|题库)"
)

TRIGGER = re.compile(ACTION, re.IGNORECASE)
CWD_HINT = re.compile(r"(?:TB-Science|sc-pseudorep|bulk-id-audit|AI出题)", re.IGNORECASE)

MSG = (
    "【出题难度优先 · 用户令 2026-11-17】出题（含返修）时**先保难度，再谈其他**——"
    "题目难度分档直接决定奖励档位；覆盖率、工时、一次过审都排在难度之后。\n"
    "1) **难度由「必须自行推断」承载**：题面给数据与交付合同即可，**不公布待推断结论**"
    "（分组数 / 类别真值 / 答案规模 / 关键参数默认值）。泄露答案＝降难度"
    "（实例：题面写出「4 组、10/10/5/5」「4×20 条」被质检直接打回）。\n"
    "2) **每个难点必须可判分**：配「可复算判据 + 正反例回归」（正例 PASS、攻击反例 FAIL、零错位）。"
    "难点若判不出来就是糊题，会被质检打回；反之「判据能拦住编造」才是真难度。\n"
    "3) **抗捷径**：每个交付字段都要证据可核验（真实 ID、可复算数值与参考一致、理由实质核验）；"
    "只填标签 / 只满足长度的字段等于送分，必须收紧。\n"
    "4) **不要用削难度换过审**：宁可多返修一轮；要删就删冗余表述，不删难点与陷阱。\n"
    "5) **汇报难度要具体**：说清难度来自哪几层（结构推断 / 口径判定 / 证据核验 / 反直觉陷阱），"
    "不要只写「较难」，也不要只报「已通过」。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    cwd = str(data.get("cwd") or "")
    if not (TRIGGER.search(prompt) or CWD_HINT.search(cwd)):
        return
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": MSG,
                }
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()