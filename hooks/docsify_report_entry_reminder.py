#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""docsify 报告入口提醒（UserPromptSubmit / PreToolUse）。

规则来源：用户 2026-11-19「不应该用 docsify 吗？写成 hook」+ memory
`preferences_report_build_workflow.md`（改文字必跑 md2docsify）+ 
`environment_reports_deploy.md`（线上主入口 = docsify）。

触发：
  - prompt 里出现 网页报告 / 报告页 / 报告链接 / docsify / REPORT.md / 汇报草稿
  - 或 PreToolUse 的命令里出现 build_combined_report.py / md2docsify.py
命中即注入一条 additionalContext，提醒主入口与两条构建命令的分工。
"""
from __future__ import annotations

import json
import re
import sys

TRIGGER = re.compile(
    r"(网页报告|报告页|报告链接|报告入口|docsify|REPORT\.md|汇报草稿|md2docsify|build_combined_report|"
    r"ppt_live|ppt-live|deck 预览|预览图|汇报 ?PPT|PPT ?草稿|"
    r"打开(一下)?(网页)?报告|打开报告|open report|打开网页)",
    re.I,
)

CONTEXT = (
    "【网页报告入口 · docsify 优先】\n"
    "0) **打开报告一律用系统默认浏览器独立开，不用 DSH 侧栏内嵌浏览器**（2026-12-05 用户令「以后都要独立打开，写成hook」）："
    "`Start-Process '<8800 的 URL>'`（或 `cmd /c start \"\" \"<url>\"`）。"
    "原因：panel 浏览器属 DSH 进程，DSH 一重启页面就被关掉（用户实际遇到「重启后网页也没了」）。"
    "侧栏浏览器只留给必须点选/登录的交互操作；纯查看报告的链接一律独立开，且要给用户可直接点的 8800 链接。\n"
    "1) 给人看的报告页主入口是 docsify 站：<项目>/report_docsify/，"
    "由 `python -X utf8 D:\\tools\\LLM-tools-yh\\quarto-yh\\md2docsify.py <report_dir> <out_dir>` 生成；"
    "`_sidebar.md` 与每节 md 都是**拷贝**，站点零构建但不会自动跟着源 md 变。\n"
    "2) 分工：**任何文字改动都要跑 md2docsify.py**；只有增删节、改图、改 `_report_config.py` 结构时才加跑 `build_combined_report.py`（产物是旧 HTML 回退站 report/pages/）。\n"
    "3) 本地预览统一走 8800：`python D:\\tools\\LLM-tools-yh\\reports_local\\serve.py 8800`，"
    "项目目录形如 `reports_local/<slug>_docsify`（junction 指向项目 report_docsify）；"
    "链接写成 `http://127.0.0.1:8800/<slug>_docsify/#/<key>/<slug>`；B_Cell_Aging 的 slug 是 `b_cell_clearance_docsify`。\n"
    "4) 不要用 `python -m http.server` 指向 `report/` 冒充网页报告——那是回退站，不是主入口。\n"
    "5) 新增「汇报草稿 · …」节时，`sub_*/_report_config.py` 的 CATEGORIES 必须含 `('draft','汇报草稿')`，否则草稿页会半挂空档（已生成但 sidebar 无归属）。\n"
    "6) **报告里要挂 PPT 逐页预览，用 md2docsify 自带的 `--ppt-live-deck MODULE=<渲染图目录>[:<cover_offset>]` + `--pptx MODULE=<pptx路径>`，"
    "绝不自己往 REPORT.md 里插图片或写派生脚本**（2026-11-23 汇报助理手写 sync_preview_into_site.py 往 md 插 `![第N页]`，被用户指出重复造轮子）。"
    "它已做好的事：渲染图拷进站点 `ppt_live/<module>/`、引用带 `?t=<mtime>` 破缓存、自动生成「汇报 PPT 第 N 页（实时渲染，改源自动更新）」、`--pptx` 给站内下载链接、`pack_docsify.py` 打包时一起带上。"
    "**offset 语义**：`page = 章内节序(0基) + cover_offset`，章内节序**不跨章累计**（被跳过的章不占号）；"
    "所以封面+章节页开头的 deck 要按「章内实际节数」试一次——2026-11-23 实测本场景 `cover_offset=0` 整体错一页、`=1` 才对，"
    "且给 deck 里没有 md 对应页（如章节页）补一个占位节，节序才与页号逐一对齐；没有对应页的节返回空串是设计内行为，不用挪文件。"
    "**跑之前先清渲染目录里比 deck 页数多的陈旧 PNG**（曾残留第 10 张，deck 只有 9 页，会挂到别的节上显示错页）。"
    "**验收**：`check_docsify_site.py --strict` 需要 playwright（常没装）；没装就逐张 HTTP 请求 md 里引用的 `src`/`href` 看是否 200，"
    "注意预览图是相对**站点根**（`<site>/ppt_live/...`）而不是相对 md 目录。"
)


def main() -> int:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}

    haystack = " ".join(
        str(data.get(k, "")) for k in ("prompt", "user_prompt", "command", "tool_input", "query")
    )
    if isinstance(data.get("tool_input"), dict):
        haystack += " " + json.dumps(data["tool_input"], ensure_ascii=False)

    if not TRIGGER.search(haystack):
        return 0

    event = data.get("hook_event_name") or data.get("hookEventName") or "UserPromptSubmit"
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": CONTEXT,
        }
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())