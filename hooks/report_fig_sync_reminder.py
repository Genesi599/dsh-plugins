#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""作图后「图库三步同步」提醒（UserPromptSubmit / PreToolUse）。

2026-11-19 踩坑：`53_plot_screen_steps_v2.py` 18:43 重画了 hex 步图（全标注版），
但报告图库没跟着更新——`report/sub_bulk/report_figs/screen_steps_grid.png` 仍停在
17:45 的旧渲染（无标注），deck 与网页报告因此显示"旧版"，用户两次追问。

本 hook 在「改图 / 重画 / 跑作图脚本 / 改 REPORT.md 图片引用」时注入三步同步清单。
"""
from __future__ import annotations

import json
import re
import sys

TRIGGER = re.compile(
    r"(save_fig|重画|改图|出新图|更新图|图库|report_figs|REPORT\.md|md2docsify|build_ppt_draft|build_combined_report"
    r"|_plot_|\.png|figure[/\\])",
    re.I,
)

CONTEXT = (
    "【作图后必做：图库三步同步】图库是**拷贝**不是 junction，脚本重画后源图不会自动流到报告与 deck。\n"
    "1) 源图（脚本 OUT，如 `D:/Projects/<proj>/<module>/figure/<stem>/*.png`）\n"
    "   → 2) `report/sub_bulk/report_figs/<stem>.png`（sub 报告图库）\n"
    "   → 3) `report/report_figs/<key>__<stem>.png`（combined 图库，带 key 前缀）\n"
    "再依次重建：`build_ppt_draft.py`（deck）→ `build_combined_report.py`（pages）→ "
    "`python -X utf8 D:\\tools\\LLM-tools-yh\\quarto-yh\\md2docsify.py <report> <report_docsify>`（站点）。\n"
    "收尾核 md5 三处一致（源图 == sub 图库 == docsify 图库）；`build_combined_report.py` **不含**孤儿检查，build 后手动跑 "
    "`report.check_orphan_pages(pages)`。\n"
    "REPORT.md 里 `<img ... alt=\"...\">` 的 alt 文字也要随图片内容改，别留上一版描述。"
)


def main() -> int:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}

    haystack = " ".join(str(data.get(k, "")) for k in ("prompt", "user_prompt", "command", "query"))
    ti = data.get("tool_input")
    if isinstance(ti, dict):
        haystack += " " + json.dumps(ti, ensure_ascii=False)

    if not TRIGGER.search(haystack):
        return 0

    event = data.get("hook_event_name") or data.get("hookEventName") or "UserPromptSubmit"
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": event, "additionalContext": CONTEXT}
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())