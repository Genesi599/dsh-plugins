# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：对话出现 Zotero / wiki / 论文 / 文献 等任务信号时，
明确引导模型去读 Hub memory 对应专题，再执行操作。

设计目标（用户 2026-08-10 要求）：不是只注入"顺序提醒"，而是
「对话提到相关任务 → 让模型真的去读记忆」，堵住"漏读记忆凭猜做"的洞。

只注入引导文本，不访问 Zotero/wiki/网络；解析失败和非匹配事件均 failure-open。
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

# 任务词 → 需要读的 Hub 记忆专题绝对路径
MEMORY_DIR = r"C:\Users\yh109\Documents\GitHub\AI-Agent-Hub\memory"

ROUTES = [
    {
        "name": "zotero",
        "trigger": re.compile(
            r"(?:zotero|本地文献库|文献库|\bBBT\b|better\s*bibtex"
            r"|citation\s*key|引文\s*[键码]|插入(到|进)?\s*zotero|放(进|入)?\s*zotero"
            r"|存(到|进)?\s*zotero|加(到|进|入)?\s*(?:到|进|入)?\s*zotero"
            r"|更新\s*zotero|zotero里|写到zotero)",
            re.IGNORECASE,
        ),
        "files": [
            f"{MEMORY_DIR}\\environment_zotero.md",
        ],
    },
    {
        "name": "wiki",
        "trigger": re.compile(
            r"(?:tiddlywiki|yhtiddly|写(?:入|到)?\s*(?:进)?\s*wiki|存(?:到|进)?\s*wiki"
            r"|放(?:进|入)?\s*wiki|加(?:到|进|入)?\s*(?:到|进|入)?\s*wiki|更新\s*wiki"
            r"|wiki里|wiki的|wiki\s+paper|这个wiki|写到wiki|(?:和|并|与)+\s*wiki|tiddler|首笔记|知识库)",
            re.IGNORECASE,
        ),
        "files": [
            f"{MEMORY_DIR}\\tiddlywiki_default_context.md",
            f"{MEMORY_DIR}\\tiddlywiki_ingest_workflow.md",
            f"{MEMORY_DIR}\\tiddlywiki_syntax.md",
            f"{MEMORY_DIR}\\tiddlywiki_entry_organization.md",
        ],
        "check": "PUT 前必跑 python scripts/wiki_markdown_check.py <text_file>（或 --stdin），exit 0 才能 PUT；Markdown 残留（**x**、*x*、[x](url)、```、`x`、# 标题）先改成 TW5 语法（''x''、//x//、[[x]]）。",
        "check2": "参考文献一律写成 [[Zotero BBT citation key]] 链接（2026-11-02 用户令）——禁止用裸 PMID / 裸 DOI / 裸 citation key 当正文引用；解析走 `python scripts/wiki_cite_lookup.py --doi|--title|--author ...`；**无 hub 就当场建（2026-12-07 用户令：改建就立马建，不要写成待建）**：Zotero 缺条目先 `POST /connector/saveItems` 入库、读全文、用 BBT key 建 hub，正文写 [[key]]；`wiki_publish.py` 已加机械门禁，正文出现「hub 待建」直接 exit 1。建不了时用纯文本 author-year 不链接，仍不许写「待建」。⚠️ preflight 的 citation-key 扫描只查裸 key，用 PMID 绕过它不算验收通过。",
    },
    {
        "name": "paper",
        "trigger": re.compile(
            r"(?:论文|文献|文章|paper|article|preprint|预印本|pubmed|biorxiv"
            r"|doi|解读.*文|总结.*文|看.*(?:论文|文献|文章))",
            re.IGNORECASE,
        ),
        "files": [
            f"{MEMORY_DIR}\\environment_zotero.md",
            f"{MEMORY_DIR}\\tiddlywiki_default_context.md",
        ],
    },
    {
        "name": "drawing",
        "trigger": re.compile(
            r"(?:画图|作图|绘图|出图|热图|色带|色块|占比|字号|字体|fontsize|"
            r"figsize|配色|legend|图例|heatmap|scatter|panel|subplot|"
            r"标注|标签|刻度|title|caption|plot|figure|"
            r"matplotlib|seaborn|savefig|drawing[_-]?yh|plt\\.\\w+|fig,\\s*ax\\s*=)",
            re.IGNORECASE,
        ),
        "files": [
            f"{MEMORY_DIR}\\drawing_standards_checklist.md",
        ],
    },
    {
        "name": "bone_marrow_aging",
        "trigger": re.compile(
            r"(?:骨髓|骨髓液体|骨髓间质|BMIF|间质液|骨髓间质液|"
            r"proteome_hc_atlas|hc_atlas|蛋白组.*定位|蛋白.*亚定位|"
            r"HPA|细胞亚定位|蛋白localiz|proteome.*localiz)",
            re.IGNORECASE,
        ),
        "files": [
            f"{MEMORY_DIR}\\bone_marrow_aging.md",
        ],
    },
    {
        # 2026-11-29 立：写周报邮件时漏读标准，凭印象问用户「发给谁」，
        # 而收件人/主题/附件格式早已固化在 preferences_weekly_report.md 第 46-51 行。
        "name": "weekly_mail",
        "trigger": re.compile(
            r"(?:周报|工作汇报|汇报邮件|weekly\s*report"
            r"|写.{0,6}邮件|发.{0,6}邮件|邮件草稿|草稿箱|发信给老师)"
            r"|(?:邮件|mail).{0,12}(?:周报|汇报)",
            re.IGNORECASE,
        ),
        "files": [
            f"{MEMORY_DIR}\\preferences_weekly_report.md",
            f"{MEMORY_DIR}\\lab_contact_directory.md",
            f"{MEMORY_DIR}\\environment_email.md",
        ],
        "check": (
            "周报邮件有固定标准（见 preferences_weekly_report.md「邮件」节），"
            "**不得凭猜或反问用户收件人**："
            "主题＝附件名 `杨航——YYYYMMDD工作汇报`（不写组序号）；"
            "主送 5 人（刘光慧 / 曲静 / 王思 / 孙淑慧 / 马帅）、抄送 2 人（辛子娟 / 耿佳琪），"
            "地址以 lab_contact_directory.md 为准（孙淑慧新邮箱 sunshuhui327@163.com）；"
            "**发件账号 `yh_599@163.com`**（配置 `~/.email_config_yh599.json`），草稿存这个账号的草稿箱——"
            "存到 `yh_claude@163.com` 用户在网页端看不到（2026-11-29 踩过）；"
            "附件只发 PDF 不发 pptx；先 APPEND 到草稿箱、回查 To/Cc 无误后再发。"
        ),
    },
]


def _find_routes(prompt: str) -> list[dict]:
    hits = []
    for route in ROUTES:
        if route["trigger"].search(prompt):
            hits.append(route)
    return hits


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    routes = _find_routes(prompt)
    if not routes:
        return

    lines = ["【任务触发 · 先读记忆（硬规则）】这条请求涉及以下主题，动手前必须先 READ 对应记忆文件并按其中规则执行，未读即算流程错误（2026-08-13 Zotero 建条目/挂 PDF 未读记忆导致重复条目+误删+附件挂错，教训固化）："]
    for r in routes:
        lines.append(f"\n- {r['name'].upper()} 相关：")
        for f in r["files"]:
            lines.append(f"  READ `{f}`")
        if r.get("check"):
            lines.append(f"  ⚠️ 完成后校验：{r['check']}")
        if r.get("check2"):
            lines.append(f"  ⚠️ 引用规范：{r['check2']}")
    lines.append("\n读取上述记忆后再执行对应动作；如 READ 返回 Truncated/部分，继续读完整。")

    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": "\n".join(lines),
                }
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
