# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 桌面临时文件归档后即删（2026-11-06 用户明确「写成hook」）。

规则: 用户把文件放桌面让「保存/存档」时 → 复制到对应 OneDrive 目录并做 SHA256
校验; 校验一致后桌面原件**直接删除,不再询问**。桌面是中转区,不是存放区。

Why: 用户多次重复「保存了吗?保存就把桌面的删了」(2026-10-30/11-01/11-06 三次
同款指令),2026-11-06 明确要求固化为自动行为。靠每轮人工记会漏,写成本 hook 后
凡命中「保存/桌面」关键词自动注入提醒。

How to apply:
- 命中关键词才注入(不是每轮),避免浪费上下文;
- 删除前必须先有已校验的存档副本(hash 一致),孤份文件(无副本)绝不删;
- 删除用 Resolve-Path 核对绝对路径后再动手,删后 Test-Path 复核。
"""
import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

KEYWORDS = re.compile(r'保存|存档|存一下|归档|桌面|save|archive|删了|删掉', re.I)

MSG = (
    "【桌面文件归档即删 · 命中「保存/桌面」关键词时强制】用户把文件放桌面让保存时:\n"
    "1. 复制到对应的正式目录(课程资料→OneDrive `202509 doctoral\\...`;其他按项目归属),复制后 SHA256 校验一致;\n"
    "2. 校验一致后**桌面原件直接删除,不用再问**「要删吗」——这是用户既定规则(2026-11-06 令),不是本轮临时指令;\n"
    "3. 删除前 Resolve-Path 核对绝对路径,删后 Test-Path 复核;孤份文件(无已校验副本)绝不删;\n"
    "4. 汇报时写清「存到哪 + 哈希一致 + 桌面已删」。"
)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    prompt = str(data.get('prompt') or '')
    if not KEYWORDS.search(prompt):
        sys.exit(0)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}}, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
