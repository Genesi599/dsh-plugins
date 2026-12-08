# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: remind agents to use Superbed for TiddlyWiki images.

This is intentionally advisory and local-only. It detects a request to upload,
embed, or externally host an image for a TiddlyWiki page, then injects the
reviewed workflow. It never uploads data, reads credentials, or alters tool
permissions.
"""
from __future__ import annotations

import json
import re
import sys
from typing import Any

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# Require both an image/hosting noun and an action or explicit platform signal.
# This avoids firing merely because a user asks what an existing figure shows.
IMAGE_SIGNAL = re.compile(
    r"(?:图片|图像|海报|截图|image|photo|poster|图床|superbed|imgdb\.cn)",
    re.IGNORECASE,
)
ACTION_SIGNAL = re.compile(
    r"(?:上传|添加|加入|插入|嵌入|放到|放进|贴到|挂到|保存|外链|图床|upload|add|insert|embed|host)",
    re.IGNORECASE,
)
WIKI_SIGNAL = re.compile(r"(?:tiddlywiki|wiki|知识库)", re.IGNORECASE)

REMINDER = """【TiddlyWiki 图片 → Superbed图床工作流】
检测到把图片上传/嵌入Wiki的请求。默认走聚合图床 Superbed（https://www.superbed.cn/），不要把聊天临时路径、Base64大图或任何token写入TiddlyWiki。

执行边界：
1. 先确认图片可公开上传且不含PHI、患者信息、原始实验数据或其他敏感内容；不满足时停下并改用用户指定的私有存储。
2. 使用受配置的Superbed上传流程；凭据只作为本机运行时秘密使用，绝不读取、打印、写入wiki、memory、代码或git。
3. 使用上传返回的 pic1.imgdb.cn 公网URL；嵌图优先采用TW5语法：
   [img width=500 [https://pic1.imgdb.cn/item/<id>.jpg?w=800&fmt=webp&q=80]]
   `?w`/`?fmt=webp`/`?q`在图床服务端处理，优先于仅用客户端width。
4. PUT wiki后验证：URL为公开 image/* 响应、tiddler readback包含图片语法、浏览器实际显示成功。

详细API与安全边界：AI-Agent-Hub/memory/environment_image_host.md。该hook只提醒，不自动上传或绕过人工审核。"""


def should_inject(data: dict[str, Any]) -> bool:
    if str(data.get("hook_event_name") or "") != "UserPromptSubmit":
        return False
    prompt = str(data.get("prompt") or "")
    if not prompt or not IMAGE_SIGNAL.search(prompt):
        return False
    return bool(ACTION_SIGNAL.search(prompt) and (WIKI_SIGNAL.search(prompt) or "图床" in prompt or "superbed" in prompt.lower()))


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    if not isinstance(payload, dict) or not should_inject(payload):
        return 0
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": REMINDER,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
