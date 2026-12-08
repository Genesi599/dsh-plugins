# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：术语 / 基因符号改动必须「全载体一起改」。

用户令 2026-12-05：「你要系统全面的看问题啊，不要我说一下你改一下，写成hook」。
连续五轮都是同一个毛病——杨航指出一处（双阳说法怪 / 小鼠符号写成大写 / 板块用词怪），
我只改他指到的那一处，图里、表里、备注里、网页报告里还留着旧写法，下一轮又被抓。

为什么触发条件是这个组合：单纯提到「报告/图」不该刷屏（这类会话每轮都在谈报告），
只有出现「改/换/不对/奇怪/还是/统一/检查」这类**修正意图**时才值得提醒一次。

输入：stdin JSON {hook_event_name, prompt, cwd, _agent_source}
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

CARRIER = re.compile(
    r"(?:周报|汇报|报告|PPT|pptx|deck|幻灯片|图注|图例|横轴|表头|表格|正文|邮件)",
    re.IGNORECASE,
)
INTENT = re.compile(
    r"(?:改|换|不对|错|奇怪|怪怪|还是|统一|检查|核一下|不一致|符号|大小写|措辞|说法)",
)

MSG = (
    "【术语/基因符号改动 = 全载体一起改 · 用户令 2026-12-05】\n"
    "杨航原话：「你要系统全面的看问题啊，不要我说一下你改一下，写成hook」。\n"
    "**改一个术语前，先把所有载体列出来扫一遍，一起改完再回话。**\n\n"
    "必查载体（少一个就会被打回）：\n"
    "1. 图内标签——横轴标题、图例、定义行（这些画在 PNG/SVG 里，改脚本重出图，不能只改 md）；\n"
    "2. PPT 可见区——主标题、副标题、前置说明、bullets；\n"
    "3. PPT 讲者备注；\n"
    "4. `REPORT.md` 同一节（前置说明/各条/PPT 页标题/备注）；\n"
    "5. 表格脚本（`scripts/*.py`）与图 sidecar `.md`；\n"
    "6. 邮件草稿正文（若已在草稿箱）。\n\n"
    "符号规则：**人/猴全大写**（FCRL5、ZEB2、ITGAX），**小鼠首字母大写其余小写**（Fcrl5、Zeb2、Itgax）。"
    "同一句里两种物种混写时逐个核，不要共用一个写法。\n\n"
    "扫一遍再动手：\n"
    "  `python -X utf8 C:/Users/yh109/Documents/GitHub/AI-Agent-Hub/hooks/scan_carrier_terms.py <报告项目目录>`\n"
    "命中为 0 才算改完；备注里的命中可保留，可见文字里的必须清零。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not (CARRIER.search(prompt) and INTENT.search(prompt)):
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