# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：检测到主题性文献检索/综述意图时，提醒优先用 ai-query-pubmed skill。

与 zotero_first_reminder.py 的分工（2026-08-07 明确）：
- 查/读/解读【具体某篇论文】→ zotero-first（先查本机 Zotero，未命中再联网）
- 检索/综述【某个主题的文献】→ 本 hook（ai-query-pubmed 双后端工具）
信号触发型——只在 prompt 含相关关键词时注入，不每轮刷；解析失败 failure-open。
"""
from __future__ import annotations

import json
import re
import sys

from paths import HUB_ROOT, SKILLS_DIR

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

TRIGGER = re.compile(
    r"(?:"
    r"文献检索|检索文献|查(?:一下|点)?文献|找(?:一下|点)?(?:相关)?文献|文献调研|"
    r"找(?:找|一下)?相关(?:文献|论文|文章|研究)|"
    r"相关(?:文献|论文|文章|研究)有|有哪些(?:相关)?(?:研究|论文|文献|文章)|"
    r"研究进展|最新进展|领域进展|该(?:领域|方向).{0,6}(?:进展|研究|文献)|"
    r"文献综述|综述(?:一下|该|这个|这块|这|某|相关|一下某)|写(?:个|一篇)?(?:文献)?综述|"
    r"(?:查|找|检索|搜)(?:一下|点|下|一|查|找|一?).{0,14}(?:相关)?(?:文献|论文|文章)|"
    r"(?:文献|论文|文章).{0,6}(?:有哪些|有什么|推荐|整理|汇总|清单)|"
    r"literature\s+(?:search|review)|survey\s+(?:the\s+)?literature|"
    r"related\s+(?:papers?|articles?|studies?|works?)|relevant\s+(?:papers?|articles?)"
    r")",
    re.IGNORECASE,
)

AI_QUERY_DIR = HUB_ROOT.parent / "web-crawler-yh" / "Pubmed" / "AI_query"
WRAPPER = SKILLS_DIR / "ai-query-pubmed" / "scripts" / "run_query.py"

MSG = (
    "【主题文献检索 → ai-query-pubmed skill】检测到你想检索/综述某主题的文献，"
    "优先用已装的双后端检索工具：\n"
    f"- 一条命令: `PYTHONPATH= {AI_QUERY_DIR.as_posix()}/.venv/Scripts/python.exe "
    f"{WRAPPER.as_posix()} \"研究问题\" --top-n 30`\n"
    "- 双后端: NCBI E-utilities(正式文献) + Europe PMC(预印本)，默认 both 互补去重\n"
    "- AI 模型已配 deepseek-v4-flash(api.deepseek.com 国内直连)；"
    "输出 CSV + Markdown 综述 + JSON 三件套\n"
    "- 若请求是查/读【具体某篇论文】，则按 Zotero-first 规则先查本机 Zotero"
    "(那是另一条 hook 管的事)；本提醒只管主题性检索/综述\n"
    "- 细节见 memory/tool_AI_query_pubmed.md"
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
