# -*- coding: utf-8 -*-
"""PreToolUse / UserPromptSubmit hook: 换图必须同步更新文字说明。

用户令（2026-11-06）: "下次别忘了，换图也要同时改文字说明，写成hook"
—— 之前 agent 换了报告图但没改 PPT/报告文字里的数字，导致图说 310 文字说 310
但新图数据是 345，图与文字不一致。

触发条件(任一):
  - PreToolUse Bash: command 含 Copy-Item/copy/cp/move/mv 且目标含 report_figs
  - PreToolUse Write/Edit: file_path 含 report_figs 且写入 .png/.svg/.pdf
  - UserPromptSubmit: prompt 含「替换|换图|replace.*fig|更新.*图」且含「report|报告|PPT」
注入方式: stdout JSON additionalContext → agent 看到强制提醒。
"""
from __future__ import annotations

import json
import re
import sys
import os

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

REMINDER = """
【换图必须同步改文字 + 文字只写观众需要知道的 · 用户令 2026-11-06（硬规则）】

你正在替换报告图库中的图片。两条规则：

## 规则一：图换了，文字必须同轮更新

必须同步更新的位置：
1. `report/sub_report/REPORT.md` 中引用该图的汇报草稿节（主信息数字 + bullets + 备注）
2. `report/sub_metab/REPORT.md` 中该图的图注（caption）
3. 如果数据来源变了，轴标签说明也要改
4. 改完后跑 `python build_all.py` 重建报告与 PPT

## 规则二：PPT 是汇报给观众看的，不是你的笔记本

**受众定位**：观众是第一次看这页的人，他们不知道也不需要知道分析过程的任何历史。

写每条可见文字前问：**「一个第一次看这页的观众，需要知道这个信息吗？」**
- ✅ 写：当前图上的事实——显著数、通路名、P/q 值、方向、化合物名
- ❌ 不写：改动历史（「原 X 条中 Y 不再显著」「保留/掉出」「校正前后对比」）
- ❌ 不写：内部分析笔记（「与上一版不同」「换成了…」「数据来源变了」）
- ❌ 不写：方法比较（「之前用 X、现在用 Y」）
- 改动说明放讲者备注；可见文字永远只描述此刻图上画的东西

反面案例（2026-11-06）：
  ❌ 「原 6 条中组氨酸、烟酸、赖氨酸、蛋白消化与 D-氨基酸代谢均不再显著」
     → 观众不知道"原 6 条"是什么，这句话对他们毫无意义
  ✅ 「上调侧仅 Tryptophan metabolism 一条通路达到名义 P<0.05（P=4.2×10⁻⁴）」
     → 观众看到什么就写什么
"""


def hook() -> dict | None:
    event = json.load(sys.stdin)
    tool = event.get("tool_name") or event.get("toolName") or ""

    # --- PreToolUse: 检测文件操作 ---
    if event.get("hook_event_name") == "PreToolUse" or tool:
        inp = event.get("tool_input") or event.get("toolInput") or {}

        # Bash: 检测 Copy-Item / cp 到 report_figs
        if tool in ("Bash", "BashTool", "Shell"):
            cmd = str(inp.get("command", ""))
            if re.search(r"(?:Copy-Item|shutil\.copy|cp |mv |move )", cmd) and "report_figs" in cmd:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                        "additionalContext": REMINDER}}

        # Write/Edit: 写入 report_figs 下的图片文件
        if tool in ("Write", "Edit", "MultiEdit", "WriteFile", "EditFile"):
            fp = str(inp.get("file_path") or inp.get("filePath") or inp.get("path") or "")
            if "report_figs" in fp and fp.endswith((".png", ".svg", ".pdf")):
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                        "additionalContext": REMINDER}}

    # --- UserPromptSubmit: 检测用户指令中的换图意图 ---
    if event.get("hook_event_name") == "UserPromptSubmit" or not tool:
        prompt = event.get("prompt") or ""
        if (re.search(r"(?:替换|换图|replace.*fig|更新.*图|重画)", prompt, re.I)
                and re.search(r"(?:report|报告|PPT|图库)", prompt, re.I)):
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                    "additionalContext": REMINDER}}

    return None


if __name__ == "__main__":
    result = hook()
    if result:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print("{}")
