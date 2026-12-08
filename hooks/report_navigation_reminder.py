# -*- coding: utf-8 -*-
"""UserPromptSubmit / PreToolUse hook: enforce report module/chapter/section semantics.

UserPromptSubmit: advisory — injects the combined-report navigation contract
when a user asks for report/web navigation changes (never blocks).

PreToolUse: blocks the two structure mistakes that actually destroyed
"sectioning" in B_Cell_Aging (2026-09-04/11, user-verified):
  1. downgrading the chunk splitter in ``_report_config.py`` to split H2 only
     (``^(#{2})``) so H3 subsections stop becoming standalone pages;
  2. adding ``###`` H3 headings (outside code fences) to ``REPORT.md`` —
     in-page H3 blocks never enter the sidebar, per user rule
     (memory: preferences_report_navigation.md — 页内分块禁用 `###`).
Everything else stays advisory-only.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

LOCK = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "_report_navigation_hook_lock.txt"
DEBOUNCE_SEC = 300

PROMPT_INTENT = re.compile(
    r"(网页|报告|report|combined|sidebar|侧边栏|导航|目录|模块|章|章节|小节|分节|独立页面|"
    r"SLIDES|CATEGORIES|SOURCE_REPORTS)",
    re.IGNORECASE,
)
STRUCTURE_ACTION = re.compile(
    r"(加|新增|拆|分|调整|修改|重构|移动|放到|变成|作为|做成|独立|导航|侧边栏|目录|模块|章|节|页)",
    re.IGNORECASE,
)
# “加一章”类请求(新章意图)——判定为 CATEGORIES 级操作
NEW_CHAPTER = re.compile(
    r"([加开新建插搞弄再来另][^。;；\n]{0,8}章|(单独|独立)一?章)", re.IGNORECASE)
REPORT_PATH = re.compile(
    r"(_report_config\.py|REPORT(?:_cross)?\.md|build_combined(?:_report)?\.py|"
    r"_combined_report_config\.py|drawing_yh[/\\]report|report[/\\].*\.py)",
    re.IGNORECASE,
)
STRUCTURE_CODE = re.compile(
    r"(SOURCE_REPORTS|CATEGORIES|SLIDES|split_by_heading|build_sidebar|super-switch|sidebar)",
    re.IGNORECASE,
)

# --- PreToolUse block 判定(窄而确定, 只拦已踩坑的两种破坏分节形态) ---
# splitter 降级: 新增字面 `^(#{2})` —— 只切 H2, H3 不再独立成页。
# 注意不要误配 `^(#{2,3})`(模板标准写法): 正则要求 `)` 紧跟 `2`。
SPLIT_H2_ONLY = re.compile(r"\^\(#\{2\}\)")
# REPORT.md 页内新增 `### ` H3 标题行(行首, fence 外)
H3_LINE = re.compile(r"^###\s+\S", re.MULTILINE)

BLOCK_REASON_SPLIT = (
    "BLOCKED by report-navigation hook: 你正在把 _report_config.py 的 chunk splitter 改成只切 H2 "
    "(^(#{2})), 这会让章内小节(H3)不再切分为独立页面, 侧边栏不再出现小节——这正是 2026-09-04 "
    "B_Cell_Aging 组图章被用户反馈\"没有分节\"的根因。模板正确写法是 `_H = re.compile(r'^(#{2,3})')` "
    "(H2+H3 都切)。若确需只切 H2, 先向用户确认理由。"
)
BLOCK_REASON_H3 = (
    "BLOCKED by report-navigation hook: 你正在向 REPORT.md 新增 `###` H3 页内标题行。"
    "页内 H3 分块不会进入侧边栏, 用户要的\"分节\"必须是 H2 + SLIDES 独立页"
    "(memory: preferences_report_navigation.md 2026-09-01 教训: 页内分块用 **粗体段落**, "
    "不写 ###; 要独立成页才写 H2 并注册 SLIDES)。"
)

REMINDER = """【网页报告三级目录硬规则 · report_navigation_reminder】
用户对“模块 / 章 / 节”的含义固定如下：
1. 模块（L1）= combined `SOURCE_REPORTS`，显示在顶部 super-switch。
2. 章（L2）= 子报告 `CATEGORIES`，显示为模块内的 category nav/tab。
3. 节/小节（L3）= 子报告 `SLIDES` 对应的独立 HTML 页面，显示在左侧 sidebar。

执行规则：
- 先判定用户说的是“章”还是“节”，再动手：**“加一章 / 新开一章 / 单独一章” = 新增一个 `CATEGORIES` 条目**（该章的 slides 挂新 category key）；**“加一节 / 分节 / 侧边栏分节 / 在某章下加一页” = 只加 `SLIDES` 条目**（复用已有 category key）。把“加一章”实现成挂进旧 category 的一个 slide 是错的（2026-08-28 性别差异节踩过：用户说“在 rescue 模块加一章”，先做成 rescue 章内 slide，被纠正后才建独立 sex_diff category）。
- 用户说“分节 / 分小节 / 分成几节 / 侧边栏分节”时，必须建立多个独立 H2 + `SLIDES` 页面；不能只在同一页增加 `###`、加粗标题或段落标题。
- 若这些节属于同一主题章，多个 `SLIDES` 必须共用同一个 category key，只在 `CATEGORIES` 保留一个概括性章；不要误把每个节各建一个 category（那会变成多个章）。
- `SLIDES` 的 heading_prefix、display_label 与 REPORT.md H2 全文必须一致；多节章的 category label 可以概括这些节。
- 修改后必须重建报告，确认目标链接实际出现在左 sidebar、每节打开独立 URL，并运行 orphan-page 检查；不能只看 DOM 或正文标题。
- 若拆旧单页，尽量保留旧 URL redirect 到该章第一节。
- 孤儿检查注意：部分项目的 `build_combined_report.py` 是模板升级前的旧拷贝、**末尾没有 `report.check_orphan_pages(OUT)`**——build 输出“done.”不等于查过孤儿；此时手动 `python -c "from drawing_yh.report import check_orphan_pages; check_orphan_pages(Path('pages'))"` 补查，或先给该项目 build 脚本补上该行（模板 `python-drawing-yh/drawing_yh/report/templates/build_combined_report_template.py` 已内置）。

开始改报告结构前先读取：
`AI-Agent-Hub/memory/preferences_report_html.md` 和
`AI-Agent-Hub/memory/preferences_report_navigation.md`。
"""


def _should_inject(data: dict) -> bool:
    event = str(data.get("hook_event_name") or "")
    if event == "UserPromptSubmit":
        prompt = str(data.get("prompt") or "")
        return bool(PROMPT_INTENT.search(prompt) and STRUCTURE_ACTION.search(prompt))
    if event == "PreToolUse":
        tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
        path = str(tool_input.get("file_path") or tool_input.get("path") or "")
        content = str(
            tool_input.get("content")
            or tool_input.get("new_string")
            or tool_input.get("patch")
            or tool_input.get("command")
            or ""
        )
        return bool(REPORT_PATH.search(path + "\n" + content) or STRUCTURE_CODE.search(content))
    return False


def _strip_fenced(text: str) -> str:
    """移除 ``` 代码块行, 使 H3 判定不误伤 fence 内的示例/代码。"""
    out = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append("")
            continue
        out.append("" if in_fence else line)
    return "\n".join(out)


def _block_text(tool_input: dict) -> str:
    """提取将被写入的内容, 只取『新增』部分:
    - V4A patch(patch 字段): 只留 `+` 行(排除 `+++` 文件头)——
      避免把『删除旧 `^(#{2})` 改回 `^(#{2,3})` 的修复操作』误拦。
    - 其余(content / new_string / command): 整段即新增。
    """
    patch = tool_input.get("patch")
    if isinstance(patch, str) and patch.strip():
        kept = []
        for line in patch.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                kept.append(line[1:])
        return "\n".join(kept)
    return str(
        tool_input.get("content")
        or tool_input.get("new_string")
        or tool_input.get("command")
        or ""
    )


def _target_path(tool_input: dict) -> str:
    """被编辑的目标文件路径。
    普通工具取 file_path/path; V4A patch 从 `*** Update File:` 行解析。
    content 里引用的路径字样不算目标(否则改 hook/测试会自拦)。"""
    path = str(tool_input.get("file_path") or tool_input.get("path") or "")
    if path:
        return path
    patch = tool_input.get("patch")
    if isinstance(patch, str):
        m = re.search(r"^\*\*\* Update File:\s*(.+?)\s*$", patch, re.MULTILINE)
        if m:
            return m.group(1).strip()
    return ""


# hook 自身与测试目录豁免: 维护本 hook 和测试时必须能写入含危险字样的代码
_EXEMPT_MARKERS = ("/hooks/", "\\hooks\\", "/tests/", "\\tests\\")


def _should_block(data: dict) -> str:
    """返回 block 理由; 空串 = 不拦截。只对 PreToolUse 编辑报告结构文件时生效。

    判定依据(_block_text 提取的新增内容 + _target_path 目标文件):
    - 目标命中 REPORT_PATH 且新增内容出现只切 H2 的 splitter 写法 `^(#{2})` → BLOCK
    - 目标是 REPORT.md 且新增内容(fence 外)出现行首 `### ` H3 标题 → BLOCK
    - AI-Agent-Hub 的 hooks/ 与 tests/ 目录豁免(维护 hook 与测试)
    """
    event = str(data.get("hook_event_name") or "")
    if event != "PreToolUse":
        return ""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    target = _target_path(tool_input)
    content = _block_text(tool_input)
    if not target or not content:
        return ""
    if any(marker in target for marker in _EXEMPT_MARKERS):
        return ""
    if not REPORT_PATH.search(target):
        return ""
    if SPLIT_H2_ONLY.search(content):
        return BLOCK_REASON_SPLIT
    if re.search(r"REPORT(?:_cross)?\.md", target, re.IGNORECASE) \
            and H3_LINE.search(_strip_fenced(content)):
        return BLOCK_REASON_H3
    return ""


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    if not isinstance(data, dict):
        return 0

    # block 判定优先于注入与 debounce: 已踩坑的破坏性编辑每次必拦
    block_reason = _should_block(data)
    if block_reason:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": block_reason,
            },
            "decision": "block",
            "reason": block_reason,
        }, ensure_ascii=False))
        return 0

    if not _should_inject(data):
        return 0

    # “加一章”意图 → 无视 debounce 强制注入(章级操作低频且高危)
    try:
        prompt = str(data.get("prompt") or "")
        force = bool(NEW_CHAPTER.search(prompt))
    except Exception:
        force = False
    try:
        now = time.time()
        if not force:
            if LOCK.exists() and now - float(LOCK.read_text(encoding="utf-8").strip() or 0) < DEBOUNCE_SEC:
                return 0
        LOCK.write_text(str(now), encoding="utf-8")
    except Exception:
        pass

    event = str(data.get("hook_event_name") or "UserPromptSubmit")
    output = {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": REMINDER,
        }
    }
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
