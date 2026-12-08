# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 图文一致提醒（杨航 2026-11-05 令）。

触发词：PPT / 幻灯片 / 演示文稿 / 配图 / 讲者备注 / 图文一致。
注入硬规则：可见文字不得超出配图范围（图上没有的模式/分组/数字不得写进该页可见文字，
细节放讲者备注）；每页改图或改文案后必须逐页核对「页号→配图覆盖范围→可见文字引用」。
"""
import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

RE = re.compile(r"(PPT|ppt|幻灯片|演示文稿|配图|讲者备注|图文一致|slides?\b|deck)", re.I)

MSG = """【图文一致 · 杨航令 2026-11-05（硬规则）】可见文字不得超出配图范围：
- 图上没有的模式/分组/类别/数字，不得写进该页可见文字；细节（另一模式的数字、未画出的对照）放**讲者备注**。
- 每页改图或改文案后必须核对一次：「页号 → 该页配图覆盖范围 → 可见文字引用」逐项过；**不一致即为不合格，不得交付**。
- 例：图只有正离子模式，可见文字就不能写负离子模式的显著条数。"""


def main() -> None:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        payload = {}
    prompt = str(payload.get("prompt") or payload.get("message") or "")
    if RE.search(prompt):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": MSG,
        }}, ensure_ascii=False))
    else:
        print(json.dumps({}, ensure_ascii=False))


if __name__ == "__main__":
    main()
