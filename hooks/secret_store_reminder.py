# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：涉及密码 / API key / token / 凭据时，强制注入「统一存 Vaultwarden」规范。

触发场景（用户提到）：密码、口令、password、API key、token、密钥、secret、凭据、credential。
注入内容（2026-11-03 用户令「以后密码和 key 都用 vaultwarden 保存管理」）：
- canonical 源 = 自建 Vaultwarden `vault.yhtiddly.fun`；Windows 凭据管理器只作本机二级缓存
- 已知条目清单（**只记名字，值绝不出现在记忆/回复里**）
- 取用流程：读 `VAULTWARDEN_MASTER` → `BW_PASSWORD` 环境变量 → `bw login` → 取值 → `bw logout`
- 明确禁止：把密钥写进 memory / git / 明文文件；内存里不必要的回显
failure-open：解析失败、非匹配事件、非凭据话题均不注入。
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
    r"(?:密码|口令|password|passwd|passphrase|api[\s_-]?key|apikey|token|令牌|密钥|私钥|secret|凭据|credential|vaultwarden|bitwarden|密码库)",
    re.IGNORECASE,
)

MSG = (
    "【凭据管理硬规则 · 2026-11-03 用户令】这条请求涉及密码 / API key / token / 凭据。按以下规范执行，**不要另起一套**：\n"
    "1) **canonical 源 = 自建 Vaultwarden** `https://vault.yhtiddly.fun`（库内条目：`112026010413` 首医SSO、"
    "`高德 API key（Web服务）`、`Stelscala Admin Token`、`WiFi 凭据`）。新凭据一律写这里"
    "（Secure Note / Login + **Hidden 自定义字段**），名称要可检索。\n"
    "2) **Windows 凭据管理器只作本机二级缓存**（免 unlock 快速读）：`VAULTWARDEN_MASTER` / `AMAP_KEY` / `CCMU_SSO`；"
    "读取用 Win32 `advapi32.CredReadW`。\n"
    "3) **取用流程**：从凭据管理器取主密码 → 经环境变量 `BW_PASSWORD` 传给 `bw login`（`%APPDATA%\\npm\\bw.cmd`）"
    "→ 取值 → **`bw logout` 清会话**。主密码/密钥**不要写进文件、命令行历史、memory 或 git**。\n"
    "4) memory 只允许记**条目名与取法**，绝不记密钥值；用完一次性的可在对话里给，但敏感项建议走凭据管理器。\n"
    "5) 若发现明文散落（如 `~/.secrets/*`、`~/*token*`），主动提出迁移到 Vaultwarden，并**先验证再删**。"
)


def _prompt_text(data: dict) -> str:
    for key in ("prompt", "user_prompt", "message", "text", "content"):
        v = data.get(key)
        if isinstance(v, str) and v.strip():
            return v
        if isinstance(v, list):
            parts = [str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in v]
            if any(p.strip() for p in parts):
                return "\n".join(parts)
    return ""


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    if data.get("hook_event_name") not in (None, "UserPromptSubmit"):
        return 0
    text = _prompt_text(data)
    if not text or not TRIGGER.search(text):
        return 0
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": MSG,
        }
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
