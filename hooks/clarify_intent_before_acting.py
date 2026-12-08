#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：用户没说清楚时先问，不要按自己的理解急着做。

用户令（2026-11-25）
--------------------
「让所有 agent 不要按自己的理解急着做，一定要问清楚我的意图再动手，我没说清楚的地方
一定要问，不要自己瞎猜」

为什么需要机械闸门
------------------
这不是「态度问题」而是**默认行为偏差**：模型看到一条短指令就会自动补全上下文，
把「优化一下」解读成「重构 + 加功能 + 改测试」，做完才发现方向错了 —— 代价是一整轮。
2026-11-25 之前踩过的实例：用户说「改进吧」，我直接改了 4 处（其中 2 处没被要求）；
用户说「整理一下」，我按自己的理解删了文件。

判据设计（只在**真的含糊**时提醒，不是每轮念经）
--------------------------------------------
太松 → 每轮刷屏，几轮之后模型就开始无视（等同没有）。
所以只在同时满足以下条件时触发：

  A. 指令**短**（< 60 字）—— 长的指令通常自带背景和约束
  B. 含**含糊动词**（优化/改进/整理/看看/处理/搞/弄/调整/完善/美化/收拾）或
     含**指代词而无具体对象**（这个/那个/它/这些，但消息里没有路径、文件名、URL）
  C. 用户**没有**明确授权自己决定（「直接」「不用问」「你看着办」「都行」等）

三条同时成立才提示。任一条不满足就放行。

为什么不放 PreToolUse
--------------------
PreToolUse 触发时模型**已经把 tool_call 生成完了**，改不了它（DSH 的 hook 只有
`additionalContext`，没有 `modifiedToolInput`）。所以要拦在**更早**的位置：
UserPromptSubmit 时期模型还没开始规划，看到提醒就会先问。

正向规则（提示里要写清楚，不只是「别乱动」）
----------------------------------------
只写「不要瞎猜」等于没说。要给出**可执行的提问方式**：
  · 需求可能有几种合理解释 → 列出 2-3 种让用户选
  · 缺必要参数（改哪个文件/哪个环境/什么标准）→ 直接问缺的那个
  · 不可逆操作（删文件/改配置/发版）→ 先说清楚要做什么再等确认

防抖：同一 session 10 分钟一次 —— 用户连续发短指令时不该被反复打断。
"""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

LOCK_DIR = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp')
DEBOUNCE_SEC = 600

# 含糊动词：没有说清「改到什么程度」「按什么标准」
VAGUE_VERB = re.compile(
    r'(优化|改进|改善|整理|收拾|看看|看一下|处理|搞一下|搞一搞|弄一下|弄一弄|'
    r'调整|完善|美化|润色|改改|改一下|动一下|理一下|收拾一下|优化下|改进下)'
)

# 指代词（需要具体对象才有意义）
DEICTIC = re.compile(r'(这个|那个|这些|那些|它|这块|那块|这里|那里|上面|刚才那个|前一版)')

# 会话里出现这些 = 有具体对象，不算含糊
CONCRETE = re.compile(
    r'([A-Za-z]:\\|/[\w.-]+/|\.(py|js|ts|json|yml|yaml|md|png|jpg|pdf|csv|xlsx|pptx|docx)\b|'
    r'https?://|第\s*\d+\s*(章|节|页|行)|L\d+|函数|类|接口|端点|端口)'
)

# 用户明确授权自己拿主意 → 不要打断
EXPLICIT_OK = re.compile(
    r'(直接(做|改|上|来|执行)|不用问|别问|不需要问|你(自己|看着)(定|办|决定|拿主意)|'
    r'随便|都行|都可以|按你说的|按你的理解|放手|你决定|自行决定|爱怎么|看着办)'
)

REMINDER = """【先确认意图，再动手 —— 这条指令有含糊处】

用户要求（2026-11-25）：**没说清楚的地方一定要问，不要按自己的理解急着做**。
本条消息同时满足「短 + 含糊动词/指代无具体对象 + 未授权自行决定」，所以先别写代码。

动手前先做三件事之一：
1. **有几种合理解释** → 列出 2–3 种让用户选（不要自己挑一个默认的）
2. **缺必要参数** → 直接问缺的那个（改哪个文件？哪个页面？按什么标准算「好」？）
3. **不可逆操作**（删文件 / 改配置 / 发版 / 重构）→ 先说清准备怎么做，等确认

什么时候不必问：用户已明确说「直接做 / 不用问 / 你看着办」，或者消息里已给出
具体文件、位置、标准。

判据：一条短指令能做≥2 种合理理解时，猜错的代价是一整轮；问一句的代价是一句话。"""


def debounce_path(session: str) -> Path:
    h = hashlib.sha1(('clarify|%s' % session).encode('utf-8')).hexdigest()[:16]
    return LOCK_DIR / ('dsh_clarify_%s.lock' % h)


def debounced(session: str) -> bool:
    p = debounce_path(session)
    now = time.time()
    try:
        if p.exists() and now - p.stat().st_mtime < DEBOUNCE_SEC:
            return True
        p.write_text(str(now), encoding='utf-8')
    except OSError:
        return False
    return False


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    if str(data.get('hook_event_name') or '') != 'UserPromptSubmit':
        sys.exit(0)

    prompt = str(data.get('prompt') or '').strip()
    session = str(data.get('session_id') or 'unknown')

    # 空消息 / 过长消息：放行
    if not prompt or len(prompt) > 60:
        sys.exit(0)

    # 明确授权自己决定：放行
    if EXPLICIT_OK.search(prompt):
        sys.exit(0)

    # 有具体对象（路径 / 文件名 / URL / 行号）：放行
    if CONCRETE.search(prompt):
        sys.exit(0)

    # 判据：含糊动词 或 指代无对象
    has_vague = bool(VAGUE_VERB.search(prompt))
    ambiguous = has_vague or bool(DEICTIC.search(prompt))

    # 纯疑问句不算「含糊指令」—— 用户本来就在问，不用再问「你要什么」。
    # 例：「今天天气怎么样」「这个报错了为什么」→ 直接答，不要反问意图。
    # 但「优化一下？」这种疑问式指令仍要提示，所以只在**没命中含糊动词**时放行。
    # 判据不能只看句尾问号 —— 用户常不打问号（「今天天气怎么样」）。
    # 改成：含疑问词且不含含糊动词 → 视为真提问，放行。
    QUESTION_WORD = re.compile(r'(什么|怎么|为什么|多少|哪|吗|呢|是不是|有没有|如何)')
    pure_question = bool(QUESTION_WORD.search(prompt)) and not has_vague
    if pure_question:
        sys.exit(0)

    # 极短指令（< 12 字）即使没命中关键词也大概率含糊
    if not ambiguous and len(prompt) >= 12:
        sys.exit(0)

    if debounced(session):
        sys.exit(0)

    sys.stdout.write(REMINDER)
    sys.stdout.flush()


if __name__ == '__main__':
    main()