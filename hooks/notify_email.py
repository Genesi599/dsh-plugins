#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Notification hook → 发邮件到日常邮箱(default_to in ~/.email_config.json = yh10954@126.com)。
Claude Code 发系统通知时触发(后台 agent/任务完成 push、或 idle 需输入),把通知内容转成邮件,
人不在电脑前也能收到。复用 utils/send_email.py(163 SMTP)。失败静默退出,绝不阻塞主流程。

睡眠时段(21:00–07:00)不打扰(用户规则 2026-09-13「我睡觉的时候你就不用给我发消息了」):
通知压入 spool(~/.hermes/notify_spool.jsonl),在白天首次触发时补发,不丢消息也不半夜叫人。
"""
import sys
import os
import json
import subprocess
_DSH_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 2026-11-12: 子进程不弹控制台窗口

SEND = r"C:/Users/yh109/Documents/GitHub/utils/send_email.py"

# 睡眠时段(21:00–07:00,跨零点)内不发送任何通知邮件。
QUIET_START_HOUR = 21
QUIET_END_HOUR = 7
SPOOL = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                     "hermes", "notify_spool.jsonl")

try:
    raw = sys.stdin.buffer.read()           # 按字节读, 显式 utf-8 解码(Notification payload 是 utf-8)
    data = json.loads(raw.decode("utf-8", errors="replace"))
except Exception:
    sys.exit(0)

msg = (data.get("message") or "").strip()
if not msg:
    sys.exit(0)
# cwd / 项目名放进标题, 多会话时好分辨
cwd = (data.get("cwd") or "").replace("\\", "/").rstrip("/")
proj = cwd.rsplit("/", 1)[-1] if cwd else ""
subject = f"[Claude{(' · ' + proj) if proj else ''}] {msg[:60]}"


def in_quiet_hours(now=None):
    """True inside the sleep window (21:00 → 07:00); the window wraps midnight."""
    from datetime import datetime
    h = (now or datetime.now()).hour
    return h >= QUIET_START_HOUR or h < QUIET_END_HOUR


def send(subject, body):
    try:
        subprocess.run([sys.executable, SEND, "--subject", subject, "--body", body],
                       timeout=30, check=False, creationflags=_DSH_NO_WINDOW)
    except Exception:
        pass


def spool_push(subject, body):
    """Hold the notification until the user is awake (never lost, never late-night)."""
    from datetime import datetime
    os.makedirs(os.path.dirname(SPOOL), exist_ok=True)
    with open(SPOOL, "a", encoding="utf-8") as f:
        f.write(json.dumps({"subject": subject, "body": body,
                            "ts": datetime.now().isoformat(timespec="seconds")},
                           ensure_ascii=False) + "\n")


def spool_flush(max_items=20):
    """Replay notifications held overnight on the first daytime invocation."""
    from datetime import datetime
    if not os.path.exists(SPOOL):
        return
    try:
        with open(SPOOL, "r", encoding="utf-8") as f:
            held = [json.loads(l) for l in f if l.strip()]
    except Exception:
        return
    for item in held[:max_items]:
        ts = (item.get("ts") or "")[5:16].replace("T", " ")
        send(f"[补发 {ts}] {item.get('subject', '')}", item.get("body", ""))
    rest = held[max_items:]
    try:
        with open(SPOOL, "w", encoding="utf-8") as f:
            for item in rest:
                f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except Exception:
        pass


if in_quiet_hours():
    spool_push(subject, msg)
    sys.exit(0)

spool_flush()
send(subject, msg)
sys.exit(0)
