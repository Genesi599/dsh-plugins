#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：对话涉及凭据/密码/API key/token 时提醒走 Vaultwarden。

触发词: password / 密码 / API key / token / 凭据 / credential / secret /
        recovery code / 恢复码 / 2FA / BW_SESSION / bw login
输出: 一段简洁提醒（canonical 源 = 自建 Vaultwarden，本地不落明文）。
"""
import json
import re
import sys

TRIGGER = re.compile(
    r"(?i)(password|密码|api[_\s]?key|token|凭据|credential|secret|"
    r"recovery[_\s]?code|恢复码|2fa|bw[_\s]?(login|session)|vault)"
)

REMINDER = """【凭据管理提醒】本条消息涉及密码/API key/token。按既有规范执行：
1. canonical 源 = 自建 Vaultwarden (vault.yhtiddly.fun)，新凭据一律写这里（Secure Note/Login + Hidden 字段）
2. 取用：凭据管理器 VAULTWARDEN_MASTER → BW_PASSWORD → bw login → 取值 → bw logout
3. 本地不落明文；memory 只记条目名与取法
4. 发现明文散落（~/.secrets/*、~/*token*）→ 主动迁移到 Vaultwarden，先验证再删
详见 memory/environment_vaultwarden.md"""


def main():
    try:
        data = json.load(sys.stdin)
        prompt = data.get("prompt", "")
        if TRIGGER.search(prompt):
            print(REMINDER)
    except (json.JSONDecodeError, Exception):
        pass  # hook 静默失败不阻断对话
    sys.exit(0)


if __name__ == "__main__":
    main()
