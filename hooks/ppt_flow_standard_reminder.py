# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：做 PPT 时强制走两条既有流程，不得从零搭页（2026-11-18 用户令）。

触发：用户消息里出现「PPT / 幻灯片 / 汇报 / 组会 / JC / Journal Club / 讲解 / 演示」等做 deck 的意图。

两条合法路线（先判定再动手）：
  A. 组会 / JC / 讲别人论文 → 复制 `PPT-yh/templates/JC_template.pptx`，在其 10 张已定型版式上填内容；
  B. 讲自己的分析结果 → 先写 `REPORT.md` 的 `## 汇报草稿 · <页名>` 节，再用
     `drawing_yh.report.ppt_engine`（或 `build_ppt_draft.mjs`）从草稿生成 deck。

禁止：用 python-pptx / ppt-maker 之类从零搭版式、自己定字号、自己画版式。
只注入规则，不读文件不联网；解析失败 / 非 UserPromptSubmit / 不匹配一律 failure-open。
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

PPT = r"(?:ppt|pptx|幻灯片|演示文稿|deck|slides?)"
INTENT = r"(?:做|生成|出|准备|改成|转成|整理成|build|make)"
JC = r"(?:组会|journal\s*club|jc\b|讲解|汇报别人的|paper\s*presentation)"
RESULT = r"(?:结果汇报|进展汇报|自己的结果|分析结果|汇报草稿|课题汇报)"

TRIGGER = re.compile(
    rf"(?:{INTENT}.{{0,14}}{PPT}|{PPT}.{{0,14}}{INTENT}|{JC}|{RESULT})",
    re.IGNORECASE,
)

MSG = (
    "【做 PPT 的固定流程 · 用户令 2026-11-18】这条请求要做演示文稿，先判定走哪条路线，不要从零搭版式。\n"
    "**A 组会 / JC / 讲别人论文** → 复制实物模板：`C:\\Users\\yh109\\Documents\\GitHub\\PPT-yh\\templates\\JC_template.pptx`"
    "（10 张已定型版式：封面 / 作者介绍 / 目录 / 单图页 / 双图页 / 章节页 / 复杂图页 / 总结 / Take-home / 致谢），"
    "在模板上填内容；工具栈在 `C:\\Users\\yh109\\Documents\\GitHub\\PPT-yh`（`pptx_live.py` 等），版式与字号见 `memory\\jc_ppt_template.md`"
    "（标题 28pt 微软雅黑加粗、正文与图注 16pt、参考文献 14pt、页码 11pt，跨页统一）。\n"
    "**B 讲自己的结果** → 先在 `report/<sub>/REPORT.md` 写 `## 汇报草稿 · <页名>` 节（必含：PPT 页标题 / PPT 副标题 / 主信息 / 主图 / 右侧 bullets / 讲者备注），"
    "再用 `drawing_yh.report.ppt_engine`（`load_draft_specs` + `build_draft_ppt`）或 `build_ppt_draft.mjs` 从草稿生成；"
    "一图一页；数字从报告节取，不另算。\n"
    "**禁止**：用 python-pptx、pptxgenjs、ppt-maker 之类从零搭版式；自己定字号配色；把图重新画一遍。\n"
    "**可见文字**按 `memory\\preferences_pptx_wording.md`：主标题英文详述、副标题与正文中文、一页 1–2 条结论、不写读图教程与内部行话；"
    "笔记/讲稿走讲者备注。**目录整洁**按 `memory\\preferences_pptx_project_hygiene.md`：每份汇报只留 1 个最终 pptx，备份放临时目录。\n"
    "若当前项目还没有 `## 汇报草稿 ·` 节，先把内容补进 REPORT.md，再生成 deck。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not prompt or not TRIGGER.search(prompt):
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