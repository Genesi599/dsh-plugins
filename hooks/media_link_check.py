# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: remind agents to emit image links correctly.

Two delivery conventions, picked by runtime (2026-10-28):
- **DSH Web GUI** (env DSH_HOME / DSH_SESSION_ID present): ONLY standard
  Markdown images with **forward slashes** render — ![alt](rel.png) or
  ![alt](C:/abs/fig.png). MEDIA: lines and #media: prefixes are Hermes-only and
  show as plain text; **backslash paths** (C:\\...) are parsed as URL scheme
  "c:" and fail with "Image preview unavailable" (2026-10-28, three failed
  attempts). Backend proof: api/file accepts any absolute path (no containment
  limit, 20 MiB cap) — see memory/environment_dsh_media_rendering.md.
- **Hermes desktop/mobile**: literal MEDIA:D:\\path\\to\\file.png line.

Why the MEDIA wording exists at all (2026-09-08, twice in one session):
- Assistant sent #media:D%3A%2F...%2B... — a broken percent-encoded path where
  %2B (a plus) replaced a backslash; the image never rendered and the user only
  noticed after delivery.

Rule injected when the reply is about to attach images (image/file/figure/图/
发我看看/attachment keywords). Cheap deterministic prompt trigger; soft
reminder, does not inspect assistant output.
"""
from __future__ import annotations

import json
import os
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TRIGGER_RE = re.compile(
    r"图片|图像|发.{0,6}(?:图|看看|我)|"
    r"IMAGE|image|figure|fig\.|plot|\.png|\.jpg|\.svg|\.pdf|"
    r"截图|看一下|画.{0,4}图|出图|attachment|MEDIA:|预览",
    re.IGNORECASE,
)

# DSH Web GUI: Markdown image + forward slashes only.
MSG_DSH = (
    "【图片投递规则 · DSH · 必须执行】给用户看本地图，两种写法都已实测可见（2026-12-03 用户确认）：\n"
    "1) **首选：标准 Markdown 图片 + 正斜杠绝对路径** —— `![说明](D:/Projects/xxx/fig.png)`；"
    "不用复制文件、不用起服务。工作区内也可写相对路径 `![说明](sub/fig.png)`。\n"
    "2) **备选：http 链接** —— 需要分享/多图时，用 "
    "`python scripts/publish_fig_http.py <png...>` 复制到 8800 站点，它会打印 `md:` 与 `url:` 两种可粘写法。\n"
    "3) **禁用**：`MEDIA:` 前缀行、`#media:` 前缀（Hermes 遗留，DSH 不解析）；"
    "**反斜杠路径**（`D:\\...` 会被 markdown 当成 URL scheme `d:` → \"Image preview unavailable\"）。\n"
    "4) 兜底：`present` 工具出文件卡片。\n"
    "5) 发送后请用户确认是否出图。"
)

# Hermes desktop/mobile: literal MEDIA line with the raw path.
MSG_HERMES = (
    "【MEDIA 图片投递规则 · 必须执行】发本地图给用户时：\n"
    "1) 首选**原样路径**：单独一行 `MEDIA:D:\\Projects\\...\\fig.png`（反斜杠原样保留，"
    "不做任何 percent-encoding），可再加一行 markdown `![fig](#media:D:\\...\\fig.png)`。\n"
    "2) 若写编码形式，只允许 %3A(:) %2F(/) %5C(\\)；**%2B 是 `+` 不是路径分隔符，出现即坏链**"
    "（2026-09-08 实发 `B_Cell_Aging%2BB_cell_bulk` 致图不可见，用户追问才发现）。\n"
    "3) 发送前自查：路径中的盘符冒号后应紧跟 `\\` 或 `/`，不出现 `%2B`/`+`；"
    "对 MEDIA 行和 markdown 链接各查一遍。\n"
    "4) 不确定编码是否正确时，退回原样反斜杠路径。"
)


def _is_hermes() -> bool:
    """是否显式要求 Hermes 的 MEDIA 文案（默认不是）。

    2026-12-03 用户令：已不再使用 Hermes，默认一律按 DSH 规则注入。
    注意本机仍装着 Hermes，HERMES_HOME 一直在环境里（实测），
    所以**不能**用它判断；只有显式设置 AI_HUB_MEDIA_MODE=hermes 才走 Hermes 文案。
    """
    return os.environ.get("AI_HUB_MEDIA_MODE", "").strip().lower() == "hermes"


def _is_dsh() -> bool:
    return not _is_hermes()


BAD_LINK_RE = re.compile(r"%2B|%2b")
# DSH 出口哨兵：MEDIA 行 / #media 前缀 / markdown 图片使用反斜杠绝对路径
DSH_BAD_RE = re.compile(
    r"^\s*MEDIA:\s*[A-Za-z]:[\\/]"
    r"|!\[[^\]]*\]\(#media:"
    r"|!\[[^\]]*\]\(\s*[A-Za-z]:\\",
    re.MULTILINE,
)


def _emit(event: str, context: str) -> None:
    out = {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }
    }
    print(json.dumps(out, ensure_ascii=False))


def main() -> int:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    if not isinstance(data, dict):
        return 0
    event = str(data.get("hook_event_name") or "")
    dsh = _is_dsh()

    if event == "UserPromptSubmit":
        prompt = str(data.get("prompt") or "")
        if not TRIGGER_RE.search(prompt):
            return 0
        _emit(event, MSG_DSH if dsh else MSG_HERMES)
        return 0

    if event == "PostTurn":
        # 出口哨兵：扫已发出的助手回复，发现坏链立即要求重发。
        extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}
        assistant = str(extra.get("assistant_response") or data.get("assistant_response") or "")
        if not assistant:
            return 0
        if dsh:
            m = DSH_BAD_RE.search(assistant)
            if not m:
                return 0
            ctx = (
                "【图片链接无效 · 立即重发】刚发出的回复里有 DSH 无法渲染的图片写法"
                f"（片段 `{m.group(0)[:40]}`）——用户看不到图。立即用**标准 Markdown 图片 + 正斜杠路径**"
                "重发，例如 `![说明](fig.png)` 或 `![说明](C:/Users/.../fig.png)`；"
                "不要写 `MEDIA:` 行、`#media:` 前缀，也不要用反斜杠 `C:\\...` 路径。"
            )
            _emit(event, ctx)
            return 0
        m = BAD_LINK_RE.search(assistant)
        if not m:
            return 0
        ctx = (
            "【MEDIA 坏链已发出 · 立即修复】你刚发出的回复里包含 %2B 编码的 media 路径"
            f"（片段 `{m.group(0)}` 附近）——用户看不到该图。下一条消息立即单独重发该图，"
            "只用原样反斜杠路径一行 `MEDIA:D:\\Projects\\...\\fig.png`，"
            "并一句话说明是坏链重发；不再写任何 percent-encoded 链接。"
        )
        _emit(event, ctx)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
