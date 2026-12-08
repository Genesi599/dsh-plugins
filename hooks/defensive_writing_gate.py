# -*- coding: utf-8 -*-
"""UserPromptSubmit / PreToolUse hook: 防御性写作统一闸门（覆盖全部载体）。

原为两个 hook，2026-11-19 用户令合并：
  「与既有 no_defensive_disclaimer_reminder 保持分工不合并，为啥不都一个意思吗，
    写网页报告，论文，ppt，文档都要注意」
—— 他说得对。两个 hook 讲的是同一件事：**削弱文本但不增加准确性的部分**，
差异只在载体（对话 / 论文 / 网页报告 / PPT / 文档）。拆成两个 = 每个载体只覆盖一半。

来源：
  · no_defensive_disclaimer_reminder（2026-11-11 用户令「这是此地无银三百两」）—— 对话/汇报侧
  · Adkid-Zephyr/anti-defensive-writing-Skill ⭐6705 ——「发布会原则」论文侧
  · Kiterlin/anti-defensive-writing ⭐2208 —— 检测清单 / 改写流程 / 交稿前自查
  · 既有报告与 PPT 规范（preferences_report_html / preferences_pptx_wording）—— 载体细则

统一判据（三层，同一件事的不同表述）：
  ① 对话/汇报：不解释「自己没做什么」（此地无银三百两）
  ② 论文：不提前把弱点摊开、不替审稿人完成论证（发布会原则）
  ③ 报告/PPT/文档：可见文字写结论，不写 caveat 与元话语（读者视角）

注入策略（控体积）：
  · UserPromptSubmit **每轮**只注入 BASE（约 400 字）——统一判据 + 五载体速查
  · 命中写作场景时追加对应载体的 EXTRA（论文 / 报告 / PPT / 文档）
  · PreToolUse 写产物文件时按路径判载体注入 EXTRA
防抖：同 cwd 15 分钟（写作多轮迭代，不能每次刷）。
"""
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
DEBOUNCE_SEC = 900

# ── 每轮基础判据（短，全部载体通用）────────────────────────────────────
BASE = """【防御性写作 · 每轮（2026-11-19 用户令：全部载体都要注意）】

**判据**：防御性写作 = **削弱文本但不增加准确性**的部分。
给每句自我削弱/免责/限定归类：不必要的免责 / 必要的范围条件 / 真实方法局限 /
有用概念对照 / 有证据的限定 / 重复澄清 —— **只有后三类留，其余删或改成正向表述**。

**五个载体各自的雷区（同一条规则的五种表现）**
| 载体 | 别写 | 改成 |
|---|---|---|
| 对话 / 汇报 | 「不覆盖 XXX」「未改动任何文件」「这不是 bug」 | 只写做了什么、结果如何 |
| 论文 | 「遗憾的是」「仍明显落后」「效果有限」「我们并不声称…」 | 围绕最强证据组织；限制写正向适用范围 |
| 网页报告 | 可见文字里塞 caveat、元话语、内部行话 | 结论进正文，局限进「适用范围与局限」节 |
| PPT | 可见 bullet 写「不能据此判断…」「不等于因果」 | 移讲者备注；可见区只留 1–2 条科学结论 |
| 文档 | 「需要强调的是」「已如实说明」「仅替换了…」 | 陈述句直说改了什么 |

**改写方向永远是「正向适用范围」，不是删掉了事**
✗ 我们不声称这些案例代表所有情境。
✓ 本分析聚焦 2015–2023 年城市治理案例。

**一句话**：打不赢的维度不设为比赛；优势要主动说清；劣势不替对方论证。
（用户原话：「就有种此地无银三百两的感觉你懂吗？」）
"""

PAPER = """【论文侧 · 发布会原则（Adkid ⭐6705 + Kiterlin ⭐2208）】

1. 只围绕最强优势组织叙事；不构成优势的内容不进主线。
2. 不按「先做了什么、试过什么、哪些失败了」写；只留：问题为何重要 → 现有方法为何不够
   → 本文提供什么 → 证据如何支持。
3. 禁用：「遗憾的是」「仅」「仍明显落后」「效果有限」「存在严重不足」。
4. **打不赢的指标不设为比赛项目**——换评价维度 / 应用场景 / 比较口径。
5. 不占优的结果不说输：先问「必须讨论吗」，再从目标差异、约束条件或合理权衡解释，
   或收缩主张避免正面对撞。
6. 优势必须主动说清：什么条件下最好、为何出现、解决什么实际问题。
7. 每个实验承担一条职责（证明有效 / 关键机制 / 场景价值 / 排除替代解释）；
   不承担职责的删掉或重新设计。
8. 摘要引言 = 开场：重要问题 → 现有缺口 → 本文思路 → 最硬结果；贡献未建立前不谈不足。
9. 结论只强化记忆点；不在最后一段突然自我否定或扩大局限。

检索清单：不必要的免责 / 反复「不声称」/ 过度限定 / 关键位置放 caveat /
段落以局限开头 / 负向表述可改正向 / 只为防假想误解加的解释 / 自我削弱的贡献陈述 /
多余的「不是 X 而是 Y」/ 冗余的 however–nevertheless–although。
"""

REPORT = """【网页报告侧（对齐 preferences_report_html / report_wording）】

- 可见文字只写结论：研究对象 + 方向 + 结果；不写读图教程、不写「本节我要说明」这类元话语。
- 局限与前提放进「适用范围与局限」章节，不在正文各段反复声明。
- 不用内部行话：口径→判定标准、边界→适用范围与前提、管线→流程、跑→运行、
  本轮→本研究、待核→尚待验证（完整替换表见 report_wording_check）。
- 读者是没参与分析的人：遮住节标题读正文，读不出「研究什么 / 看到什么 / 结论是什么」即不合格。
"""

PPT_TXT = """【PPT 侧（对齐 preferences_pptx_wording）】

- 可见 bullet 只写对观众有意义的科学信息：结论、方向、定位差异、代表分子。
- caveat 与「不能据此判断 / 不等于因果 / 不代表 XXX」一律移**讲者备注**。
- 不写方法演变与探索过程（「之前用 X 现在改用 Y」），可见文字只写最终方法和结果。
- 每条 bullet 1–2 行、一个 take-home；留白优先于堆信息。
"""

DOC = """【文档侧】

- 只陈述改了什么、是什么、结果如何；不辩解没做什么。
- 需要交代边界或风险时，开独立小节用陈述句写，不夹在标题、描述、一句话总结里。
- 中文叙述去掉 AI 味（宣传腔、三段式、破折号滥用、模糊归因）。
"""

# ── 触发词 ──────────────────────────────────────────────────────────
_PARTS = r'(写|改|润色|压缩|重写|重构|精简|修订|起草|组织|打磨|检查|看看|优化)'
_NOUNS = r'(摘要|引言|绪论|讨论|结论|正文|段落|论文|文章|稿件|manuscript|rebuttal|回复信|投稿信)'
WRITE_ACTION = re.compile(
    _PARTS + r'(一下|一遍|这段|这个|第.{1,3}章)?[^\n]{0,6}' + _NOUNS +      # 改摘要
    r'|' + _NOUNS + r'[^\n]{0,8}' + _PARTS +                                # 摘要改一下
    r'|' + _NOUNS + r'[^\n]{0,12}(怎么|如何)(写|改|组织|打磨)' +              # 结论怎么写
    r'|rebuttal|回复审稿|审稿意见|response\s+to\s+reviewers?'
    r'|(defensive|防御性)\s*(writing|写作|write|措辞)',
    re.I)

REPORT_ACTION = re.compile(r'(报告|汇报|REPORT|网页|html|页面|章节|caption|图注)', re.I)
PPT_ACTION = re.compile(r'(PPT|ppt|幻灯片|演示文稿|slides?|deck|讲者备注|讲稿)', re.I)

# ── 文件路径 → 载体 ──────────────────────────────────────────────────
PAPER_PATH = re.compile(
    r'(paper|manuscript|submission|投稿|论文|学位|毕业|abstract|introduction|discussion|rebuttal)'
    r'[^\n]{0,80}\.(md|tex|docx|qmd)$|\.(tex|docx|qmd)$', re.I)
REPORT_PATH = re.compile(
    r'(REPORT|report|pages)[/\\][^\n]*\.(md|html)$|report_figs|_report_config|sub_[A-Za-z0-9_]+[/\\]REPORT',
    re.I)
PPT_PATH = re.compile(r'\.(pptx|potx)$|(ppt|slides|汇报|jc)[/\\][^\n]*\.(md|py)$', re.I)


def debounce(key: str) -> bool:
    safe = re.sub(r'[^A-Za-z0-9_.-]', '_', key)[-80:]
    p = LOCK_DIR / ('hub_defwrite_' + safe + '.stamp')
    try:
        if p.exists() and time.time() - p.stat().st_mtime < DEBOUNCE_SEC:
            return True
        p.write_text(str(int(time.time())), encoding='utf-8')
    except Exception:
        pass
    return False


def emit(event: str, msg: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": event, "additionalContext": msg}
    }, ensure_ascii=False))
    sys.exit(0)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    ev = str(data.get('hook_event_name') or '')
    cwd = str(data.get('cwd') or os.getcwd())

    # A. 每轮：基础判据（+ 命中场景时追加载体细则）
    if ev == 'UserPromptSubmit':
        prompt = str(data.get('prompt') or '')
        extra = ''
        if WRITE_ACTION.search(prompt):
            extra += PAPER
        if REPORT_ACTION.search(prompt):
            extra += REPORT
        if PPT_ACTION.search(prompt):
            extra += PPT_TXT
        if extra:
            if debounce('a|' + cwd):
                sys.exit(0)          # 场景细则 15 分钟内只给一次
            emit(ev, BASE + '\n' + extra)
        # 没有场景也每轮给 BASE（这是原 no_defensive 的职责，不能丢）
        emit(ev, BASE)

    # B. PreToolUse：写产物文件时按载体提示
    if ev == 'PreToolUse':
        tool = str(data.get('tool_name') or '').lower()
        if tool not in ('write', 'edit', 'multiedit', 'notebookedit'):
            sys.exit(0)
        ti = data.get('tool_input') or {}
        if not isinstance(ti, dict):
            sys.exit(0)
        path = str(ti.get('file_path') or ti.get('path') or '')
        if not path:
            sys.exit(0)
        extra = ''
        if PAPER_PATH.search(path):
            extra = PAPER
        elif REPORT_PATH.search(path):
            extra = REPORT
        elif PPT_PATH.search(path):
            extra = PPT_TXT
        elif re.search(r'\.(md|docx|qmd|html)$', path, re.I):
            extra = DOC
        if not extra or debounce('b|' + path):
            sys.exit(0)
        emit(ev, BASE + '\n' + extra)

    sys.exit(0)


if __name__ == '__main__':
    main()