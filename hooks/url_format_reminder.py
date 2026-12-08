# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: remind agents to emit local report URLs correctly.

Why:
- Bare/code-block localhost and 127.0.0.1 URLs repeatedly disappeared in the
  Hermes dark chat renderer (2026-07-29).
- Explicit Markdown links, e.g. ``[打开报告](http://127.0.0.1:8800/...)``,
  rendered and were clickable.
- Agents repeatedly gave file paths instead of 8800 URLs, or started
  temporary servers on other ports (2026-08-24).

This is a cheap, deterministic prompt trigger. It does not inspect or rewrite
assistant output and therefore remains a soft reminder rather than a blocker.
"""
from __future__ import annotations

import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TRIGGER_RE = re.compile(
    r"https?://|"
    r"\blocalhost\b|"
    r"127\.0\.0\.1|"
    r"(?:本地|报告|网页|页面|站点|网站).{0,8}(?:网址|地址|链接|入口)|"
    r"(?:网址|地址|链接|入口).{0,8}(?:本地|报告|网页|页面|站点|网站)|"
    r"(?:发|给|打开|访问|点击).{0,8}(?:网址|链接|地址)|"
    r"(?:网址|链接|地址).{0,8}(?:发|给|打开|访问|点击)",
    re.IGNORECASE,
)

REPORT_LOCAL_RULE = (
    "【本地报告链接规则 · 必须执行】用户要报告链接/网址时："
    "①统一用 8800 端口(http://127.0.0.1:8800/<project>/pages/...)，"
    "不要给文件路径、不要启动临时服务器、不要用其他端口。"
    "②必须写成显式 Markdown 链接 `[点击打开报告](http://127.0.0.1:8800/...)`，"
    "不要裸URL/代码块/拆两段。多个地址一行一个链接。"
    "③如果不确定项目挂载路径，curl http://127.0.0.1:8800/ 取HTML grep href即可查出。"
)

MSG = (
    REPORT_LOCAL_RULE
    + "不要只发裸URL，不要只放在代码块，不要把URL拆成两段；当前Hermes深色聊天界面可能把这些形式"
    "整段隐藏，但显式Markdown链接已由用户实测可点击。多个地址一行一个链接。"
    "URL右括号后先留空格再写说明，避免中文标点或括号被auto-linkify吞入地址。"
)


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return 0
    prompt = str(data.get("prompt") or "")
    if not TRIGGER_RE.search(prompt):
        return 0
    out = {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": MSG,
        }
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
