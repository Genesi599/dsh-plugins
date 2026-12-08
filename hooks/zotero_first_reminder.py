# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：查看具体论文时，强制先查本机 Zotero，未命中再联网。

该 hook 只注入执行顺序，不直接访问 Zotero 或网络；解析失败和非匹配事件均 failure-open。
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

PAPER = r"(?:论文|文献|文章|paper|article|preprint|预印本|pubmed|biorxiv|medrxiv|arxiv|doi)"
ACTION = r"(?:看|读|查|找|讲|解读|总结|概括|介绍|分析|翻译|评价|review|read|summari[sz]e|explain|analy[sz]e|find|look\s+up)"
TRIGGER = re.compile(
    rf"(?:{ACTION}.{{0,20}}{PAPER}|{PAPER}.{{0,20}}{ACTION}|"
    rf"(?:这|那|某|本|该)(?:一)?篇(?:论文|文献|文章)|"
    rf"(?:this|that)\s+(?:paper|article|preprint))",
    re.IGNORECASE,
)

MSG = (
    "【查看论文先查 Zotero · 用户明确规则 2026-07-18】这条请求涉及查看、解读或总结具体论文。\n"
    "动手前 **必须先 READ** `C:\\Users\\yh109\\Documents\\GitHub\\AI-Agent-Hub\\memory\\environment_zotero.md`，"
    "按其中的 local API 端点、connector 写入通道和 BBT citation key 取法执行，不要凭印象猜测。\n"
    "必须遵循以下顺序：\n"
    "1) 联网搜索前，先确认本机 Zotero 是否已有该论文；优先按完整标题，再用 DOI、作者或标题关键词查询。\n"
    "2) Zotero 命中：直接使用本地条目、全文索引、附件 PDF 或笔记完成任务，不重复联网找同一论文。\n"
    "3) Zotero 未命中或本地全文不足：明确确认未命中后，才使用 PubMed、Crossref、期刊官网或其他网络来源。\n"
    "4) 回答中简短说明‘Zotero 已找到’或‘Zotero 未找到，已联网查询’。\n"
    "本机 Zotero local API：localhost:23119（无需 key）；若只读路径返回 400 / 不支持方法，说明 local API 只读，"
    "写条目要走 connector `POST /connector/saveItems`（详情见 READ 的 environment_zotero.md）。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not TRIGGER.search(prompt):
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
