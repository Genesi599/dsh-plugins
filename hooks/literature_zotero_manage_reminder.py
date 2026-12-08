# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：所有文献一律用 Zotero 管理（2026-11-18 用户令）。

触发：对话里出现文献获取/管理动作——下载文献、取全文、付费墙、科研通、挂 PDF、
读/看某篇论文并要落地、或明确说"放到/存到/管理"文献。

要点（只注入规则，不访问 Zotero 或网络；解析失败与非匹配事件均 failure-open）：
  · 拿到 PDF 的终点是 Zotero（条目 + PDF 附件），不是项目目录；
  · 取全文顺序：本地已有（桌面/下载/Zotero storage）→ 出版社页面（遇机器人验证请用户点，
    遇机构登录才算真墙）→ 才走科研通；
  · 建条目 + 挂附件都走 local API / connector，字段规范见 environment_zotero.md。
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

FETCH = r"(?:下载|下到|取回|取全文|拿全文|全文|pdf|付费墙|科研通|ablesci|zotero|文献库|入库|挂\s*pdf|存到|放到|管理)"
PAPER = r"(?:文献|论文|文章|paper|article|preprint|预印本|doi|pubmed|出版社|期刊)"
VERB = r"(?:下载|找|取|拿|要|读|看|整理|管理|存|放|挂|入库|收集|汇总)"

TRIGGER = re.compile(
    rf"(?:{FETCH}.{{0,24}}{PAPER}|{PAPER}.{{0,24}}{FETCH}|"
    rf"{VERB}.{{0,20}}(?:文献|论文|paper)|"
    rf"(?:所有|全部|每篇).{{0,10}}(?:文献|论文).{{0,20}}(?:zotero|管理|入库))",
    re.IGNORECASE,
)

MSG = (
    "【文献一律用 Zotero 管理 · 用户令 2026-11-18】这条请求涉及文献获取或管理。\n"
    "**终点是 Zotero**：条目 + PDF 附件；项目目录（如 `literature/pdfs/`）只作抽文本用的工作副本。\n"
    "执行顺序：\n"
    "1) 先查本地是否已有：`~/Desktop`、`~/Downloads`、Zotero storage（`Nutster/1/Zotero/storage/`）。\n"
    "2) 再试出版社页面：内置浏览器打开 PDF 直链（Wiley 用 `/doi/pdfdirect/<DOI>`）。\n"
    "   —— 标题是「Just a moment...」/ Turnstile = 只是机器人验证 → 请用户在内置浏览器点一下，再用 `dsh_browser_download` 取（存到 `~/Downloads`）；\n"
    "   —— 跳到学校/机构列表（Shibboleth、sams-sigma 等）= 真机构墙 → 让用户登录机构账号，或才走科研通。\n"
    "3) 科研通只在真付费墙时用（无需每次征求许可，默认悬赏 10 分/篇）。\n"
    "4) 入库：按 DOI 查 `/api/users/<id>/items?q=<DOI>` → 缺则 `POST /connector/saveItems` 建 journalArticle → "
    "`POST /yh-zotero-bridge/attach-file` 挂 PDF（`fileBaseName` 写「作者 年份 期刊 关键词」）→ 回读 `citationKey`。\n"
    "5) 报告里引用文献一律用 BBT citation key（`[[Author_Year_Keyword]]`），不用裸 PMID/DOI。\n"
    "字段与端点细节见 `memory/environment_zotero.md`；科研通实操见 `memory/preferences_ablesci.md`。"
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