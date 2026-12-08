# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 每轮检查用户输入有无"该沉淀进 memory"的信号,命中即提醒更新。

Why: 用户要"每轮提醒更新 memory"。但无脑每轮注入相同提醒 → token 浪费 + 模型麻木。
改成信号检测:每轮都跑,只在 prompt 含规则/纠正/路径/工具/项目信号时注入强提醒(普通轮静默)。

2026-12-03 修订（用户令「想想办法，不然下次肯定还会疏漏」）:
  1. SIGNALS 扩展——原正则只认「不要/应该/记一下/新路径/新工具」，
     **「这是侯彭姣的另外一个蛋白组数据，后续可能要分析」这类新项目/新数据/图片信号全漏**，
     导致 hook 静默、信息只留在对话里丢失。现补上新项目/新数据线/实验设计/图片附件/组学词。
  2. 提醒文本删掉「若本轮信号只是路过提及…可忽略本提醒」这个逃生口。
  3. 明确写入「黑板 ≤22K bytes 与 memory 是两套系统，黑板超限不等于无法记录」——
     这是 2026-12-03 实际犯的错（拿黑板超限当不记 memory 的理由）。

注入走 hookSpecificOutput.additionalContext。
"""
import json
import re
import sys

try:  # hook stdin/stdout 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

# 规则/纠正/路径/工具/项目/数据/图片 信号(命中即提醒判断是否更新 memory)
SIGNALS = re.compile(
    # —— 规则 / 纠正 / 偏好 ——
    r'(不要|别这样|别老|应该|下次|以后都|以后别|记一下|记住|记到|写进记忆|记忆里|'
    r'改成|改为|规则|约定|偏好|确认|就这样|就用这|保持这|统一用|'
    # —— 路径 / 工具 / 环境 ——
    r'新建.{0,4}repo|新路径|新目录|迁移到|换成|装了|装好|新工具|新的?API|新模型|新依赖|新插件|新装|'
    # —— 新项目 / 新数据线 / 实验设计（2026-12-03 新增，原正则的最大盲区）——
    r'新的?项目|另外.{0,8}数据|另一个.{0,8}数据|别的.{0,8}数据|后面的?项目|'
    r'后续.{0,10}(分析|要做|要做|跟进|处理)|接下来.{0,10}(分析|做)|'
    r'实验设计|样本设计|测序策略|上机|建库|'
    # —— 组学/数据类型词（命中即说明有实质数据话题）——
    r'蛋白组|蛋白质组|代谢组|转录组|单细胞|空间组|基因组|'
    r'质谱|色谱|测序|芯片|流式|免疫组化|western|WB|qPCR|'
    # —— 图片 / 附件 / 文件（用户发图往往承载关键实验信息）——
    r'这个?(图|截图|图片|照片)|上面那[张个]图|这张图|附件|'
    r'\.(?:jpg|jpeg|png|gif|pdf|bmp|tif|tiff|raw|dia|wiff|xlsx|docx|pptx)\b|'
    r'Image\s*"|sha256|request preview)'
)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    prompt = data.get('prompt', '')
    if not prompt or not SIGNALS.search(prompt):
        sys.exit(0)

    # 图片/附件存在时用更强的措辞
    has_media = bool(re.search(
        r'(?:\.(?:jpg|jpeg|png|gif|bmp|tif|tiff)\b|Image\s*"|sha256|request preview)', prompt))

    msg = (
        "【记忆自检 · 本轮命中规则/纠正/路径/工具/项目信号】判断是否该沉淀进 memory,该记就**立即写**(别等用户说\"记一下\"):\n"
        "- 用户新规则 / 纠正 / 确认偏好 → `preferences.md`(带 **Why** + **How to apply**)\n"
        "- 新路径 / repo / 项目 → `workspace.md`\n"
        "- 新工具 / API / 模型 / 依赖 → `environment.md`\n"
        "- **新项目 / 新数据线 / 实验设计 / 组学数据事实 → 建专题 memory 文件 + 在对应 `index_*.md` 加索引行**\n"
        "\n"
        "⚠️ **黑板(board.md)的 ≤22,000 bytes 是独立限制，黑板超限不等于无法记录**——\n"
        "   memory 专题文件是另一套系统，照记不误（2026-12-03 实际犯过这个错）。\n"
        "⚠️ 只在对话里出现、没落进文件或记忆的信息，下个会话就丢了。用户说\"后续可能要\"也要记。\n"
        "写后同步索引;任何 memory 文件 ≤ 22000 chars。"
    )
    if has_media:
        msg += (
            "\n\n【本轮含图片/附件】先做两件事再做别的：\n"
            "① 把图片/附件从临时目录**落盘到项目目录**(含 SHA256)；\n"
            "② 从图里读出的实质信息(实验流程/分组/结果/数值)写进专题 memory。"
        )

    out = {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": msg,
        }
    }
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()