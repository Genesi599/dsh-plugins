# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：涉及收发邮件时，先按本机 163 工具链执行，不要现场猜配置。

该 hook 只注入工具链要点，不访问网络或邮箱；解析失败与非匹配事件均 failure-open。
完整细节见 memory/environment_email.md。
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

TRIGGER = re.compile(
    r"(?:邮件|邮箱|发信|收信|回信|抄送|主送|附件发|"
    r"e-?mail|mail\b|imap|smtp|inbox)",
    re.IGNORECASE,
)

MSG = (
    "【收发邮件 · 本机 163 工具链（2026-11-23 立为 hook）】\n"
    "动手前先 READ `AI-Agent-Hub/memory/environment_email.md`，别现场猜 SMTP/IMAP 配置。要点：\n"
    "**发信**：`utils/send_email.py`（163 SMTP 已可用）——"
    "`from send_email import send_email; send_email(to, subject, body, attachments=[...])`；"
    "CLI `python send_email.py --to X --subject X --body X --attach 图.png`。465 SSL，配 587 自动 STARTTLS。\n"
    "**收信**：`utils/check_email.py` —— `from check_email import check_inbox; check_inbox(unseen_only=True, limit=5)`。"
    "只查看不改已读时用 `select('INBOX', readonly=True)` + `BODY.PEEK[]`，"
    "不要用 `check_inbox(mark_read=False)`（当前实现会清 `\\Seen`）。IMAP 登录后必须先发 RFC 2971 `ID`，否则报 Unsafe Login（代码已内置）。\n"
    "**带图 HTML**：`utils/mail_html.py`（`send_html(subject, md_body)`）；"
    "**图片必须内联嵌正文**，不当附件（`--inline` / `--attach` 的图片都会自动嵌）。状态汇报默认走 mail_html。\n"
    "**账号**：发件账号 `yh_claude@163.com`（配置 `~/.email_config.json`），`default_to` = `yh10954@126.com`（用户日常邮箱，无须带 `--to`）；"
    "第二个收发账号 `yh_599@163.com`（配置 `~/.email_config_yh599.json`，CLI 无 config 参数，须 import 后传 `check_inbox(config=cfg)`）——**用户的工作邮件（导师/同学）多在这个箱**。"
    "凭据在上述 JSON 里（仓库外），**永不读取/打印/提交**。\n"
    "**脚本真实路径**：`C:\\Users\\yh109\\Documents\\GitHub\\utils\\`（不是仓库内 `utils/`，别按相对路径找）。\n"
    "**Python 3.12 坑**：`imaplib` 会报 `KeyError: 'ID'`，必须先 `imaplib.Commands[\"ID\"] = (\"AUTH\", \"SELECTED\")` 再发 `_simple_command(\"ID\", ...)`，否则 163 回 `Unsafe Login`。\n"
    "**两个硬坑**：① 附件路径用 `D:/...` 正斜杠绝对路径，`/d/...` 会被 git-bash 转义成 `\\d\\` 报 FileNotFoundError；"
    "② 中文正文必须由 Python Unicode 字符串生成并经 `set_content()` 发送，不要把已乱码的 shell 文本塞进邮件；"
    "发「完成/进度」类邮件前重新核验真实状态，别发旧快照。\n"
    "**草稿**（不发送）：IMAP `APPEND` 到 `\\Drafts` 文件夹，先 `LIST`/`SPECIAL-USE` 找真实名（163 实测 `&g0l6P3ux-`），"
    "APPEND 后只读回查新 UID 核对 Message-ID/To/Cc/Subject/\\Draft；改草稿按「先追加修正版→回查→精确删旧 UID」，"
    "禁止普通 `EXPUNGE`。"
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