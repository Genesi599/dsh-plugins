# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：汇报页可见文字用成雪峰样例的整句风格，不写「标签：」分栏。

用户令 2026-12-05：「P2、P4 也统一成成雪峰的整句风格，写成hook」。

成雪峰样例（`.hub/projects/工作汇报/样例-同学汇报/2-12-成雪峰-20261123.pdf`）的可见正文长这样：

    SERPINF1 基因编码 PEDF（色素上皮衍生因子），是 SERPIN 超家族的非抑制型成员。
    食蟹猴RPE组织中检测到SERPINF1阳性信号，且定位在细胞质，无论单标还是双标，抗体染色效果均较好。
    使用组织切片为04-OM-CR，09-OM-CR。

三个特征：
1. **主语是研究对象**（食蟹猴 RPE 组织），不是「我这一页要看什么」；
2. **整句陈述**，一条一句，句末带句号；
3. **没有「目的：」「方法：」「结果：」这类冒号分栏**——那是分析者的栏目表，不是给观众的句子。

为什么触发条件是这个组合：只在写汇报页/报告时才有意义，泛化的"报告"（如 bug 报告）
不该刷屏；两者同时命中才注入。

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

REPORT = re.compile(
    r"(?:周报|汇报|PPT|pptx|deck|幻灯片|报告页|汇报页|结果页|正文|bullets?|可见文字)",
    re.IGNORECASE,
)
WRITE = re.compile(r"(?:写|改|重写|调整|润色|组织|措辞|风格|文案)")

MSG = (
    "【汇报可见文字 = 成雪峰整句风格 · 用户令 2026-12-05】\n"
    "用户原话：「P2、P4 也统一成成雪峰的整句风格，写成hook」。\n\n"
    "样例长这样（成雪峰 2026-11-23 周报 P2）：\n"
    "  SERPINF1 基因编码 PEDF，是 SERPIN 超家族的非抑制型成员。\n"
    "  食蟹猴RPE组织中检测到SERPINF1阳性信号，且定位在细胞质，抗体染色效果均较好。\n"
    "  使用组织切片为04-OM-CR，09-OM-CR。\n\n"
    "**三条硬规则**：\n"
    "1. **不用「标签：」分栏**——`目的：` / `定义：` / `数据：` / `结果：` / `筛选标准：` / `文献证据：`\n"
    "   一律去掉，改成一个完整句子。\n"
    "2. **主语是研究对象**（B 细胞、Il16、食蟹猴 RPE 组织），不写「这一页要看什么」。\n"
    "3. **一条一句，句末有句号**；bullet 之间靠内容区分，不靠前缀区分。\n\n"
    "**检验方法**：遮住页面标题读每条 bullet，能独立读懂且像一句人话才算过。\n"
    "扫一遍再交付：\n"
    "  `python -X utf8 C:/Users/yh109/Documents/GitHub/AI-Agent-Hub/hooks/scan_carrier_terms.py <报告项目目录>`\n"
    "它会报出所有仍带「目的：」「结果：」这类前缀的行。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not (REPORT.search(prompt) and WRITE.search(prompt)):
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