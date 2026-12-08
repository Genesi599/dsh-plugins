#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Block unlabeled outbound Weixin messages from non-Weixin sessions.

The documented cross-session send path is ``hermes send --to weixin``.  A
Weixin gateway reply does not use this CLI, so requiring a source label on the
CLI path naturally exempts the dedicated Weixin session while covering Desktop,
CLI, Claude, and Codex conversations that proactively message the user.
"""
from __future__ import annotations

import json
import re
import sys
from typing import Any


SEND_RE = re.compile(r"\bhermes(?:\.exe)?[\"']?\s+send\b", re.IGNORECASE)
WEIXIN_TARGET_RE = re.compile(
    r"(?:--to(?:\s*=\s*|\s+)|-t\s+)[\"']?weixin(?=[:\s\"']|$)",
    re.IGNORECASE,
)
LIST_RE = re.compile(r"(?:^|\s)(?:--list|-l)(?=\s|$)", re.IGNORECASE)
SOURCE_LABEL_RE = re.compile(r"【对话：\s*[^】\r\n]+\s*】")
BLOCK_MESSAGE = (
    "[weixin_source_label_check] 非 Weixin 专用 Session 主动发微信时，消息首行必须标注"
    "当前对话名，格式：`【对话：<当前对话名>】\\n消息正文`。请补上真实 Session title 后重试；"
    "不要使用泛称、Session ID 或省略来源。"
)


def _configure_stdio() -> None:
    for stream, kwargs in (
        (sys.stdin, {"encoding": "utf-8", "errors": "replace"}),
        (sys.stdout, {"encoding": "utf-8"}),
        (sys.stderr, {"encoding": "utf-8"}),
    ):
        try:
            stream.reconfigure(**kwargs)
        except Exception:
            pass


def _command_text(tool_input: dict[str, Any]) -> str:
    values: list[str] = []
    for key in ("command", "cmd"):
        value = tool_input.get(key)
        if isinstance(value, (list, tuple)):
            values.extend(str(item) for item in value)
        elif value is not None:
            values.append(str(value))
    return "\n".join(values)


def _outbound_weixin_segments(command: str) -> list[str]:
    segments = re.split(r"(?:&&|;|\r?\n)", command)
    outbound: list[str] = []
    for segment in segments:
        if not SEND_RE.search(segment) or not WEIXIN_TARGET_RE.search(segment):
            continue
        if LIST_RE.search(segment) or "--help" in segment:
            continue
        outbound.append(segment)
    return outbound


def violation(command: str) -> bool:
    segments = _outbound_weixin_segments(command)
    return bool(segments) and any(not SOURCE_LABEL_RE.search(segment) for segment in segments)


def block_payload() -> dict[str, Any]:
    return {
        "decision": "block",
        "reason": BLOCK_MESSAGE,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": BLOCK_MESSAGE,
        },
    }


def main() -> int:
    _configure_stdio()
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return 0
    if not isinstance(data, dict) or data.get("hook_event_name") != "PreToolUse":
        return 0

    tool_input = data.get("tool_input")
    command = _command_text(tool_input if isinstance(tool_input, dict) else {})
    if not command or not violation(command):
        return 0

    print(json.dumps(block_payload(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
