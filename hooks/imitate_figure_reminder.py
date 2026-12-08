# -*- coding: utf-8 -*-
"""UserPromptSubmit hook:检测“仿照某图画新图/改图”意图,命中则注入“找源代码改、不从头重写”规则(2026-06-16 用户明确)。

触发 = prompt 同时含 仿照类动词(仿照/照着/参照/模仿/比照/依照…)+ 图对象(图/figure/fig/plot/png…)。
注入走 stdout JSON additionalContext(Claude Code hook API)。规则全文见 preferences_drawing.md / drawing_standards_checklist.md(## 0 节)。

Why:用户说“仿照 X 图画新图”= 要在 X 图源代码上改,不是照视觉从头重写;memory 易漏轮,hook 命中关键词强制注入。
"""
import json, sys, re

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

IMITATE = re.compile(
    '仿照|仿造|照着|照这张|照这个|照那张|照那个|参照|比照|模仿|依照|按这张|按那张|'
    'mimic|replicate|based on|like this fig|like this plot',
    re.IGNORECASE,
)
FIGURE = re.compile(
    '图|figure|fig|plot|chart|panel|png|svg|pdf|umap|tsne|heatmap|scatter|'
    'volcano|dotplot|chord|venn|barplot|boxplot|violin',
    re.IGNORECASE,
)

MSG = """【仿照图规则 · 命中“仿照某图画新图/改图”】用户说“仿照/照着/参照 X 图画新图(或改图)” = 先找到 X 图的生成源代码、在源代码基础上改,不是照图的表面视觉形式从头新写脚本:
- 先找源脚本:目标图同目录 <stem>.py / <stem>.snapshot.py(snapshot 横幅含源脚本绝对路径)、projects-yh/<project>/ 相应子目录、或 drawing-yh 模块
- 找到 → 读它 → 在其上改,保留原样式与数据处理骨架,只动该变的部分
- 找不到源码 → 先问用户“这张图哪个脚本生成的 / 图在哪”,不要从零造新脚本
- 完整规则见 preferences_drawing.md / drawing_standards_checklist.md(## 0 节)"""


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    text = data.get('prompt', '') or ''
    if not text or not IMITATE.search(text) or not FIGURE.search(text):
        sys.exit(0)
    print(json.dumps(
        {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}},
        ensure_ascii=False,
    ))
    sys.exit(0)


if __name__ == '__main__':
    main()
