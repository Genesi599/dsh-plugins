# -*- coding: utf-8 -*-
"""PreToolUse / UserPromptSubmit hook: 检测改 PPT 意图 → 强制注入统一文字标准

触发(任一):
  - UserPromptSubmit: prompt 含 PPT 关键词(幻灯片/演示文稿/PPT/封面/标题页/汇报文字说明/周报 PPT 文件名)
  - PreToolUse Bash/PowerShell: command 含 PPT COM 关键词
    (PowerPoint.Application / Presentations / SectionProperties / .pptx / win32com / GetActiveObject)

每次匹配都注入一次。注入方式 = stdout JSON additionalContext。

Why: 2026-06-25 改 bulk 标题时忘了 preferences_pptx_com §5「标题优先英文」,误把标题改成中文被用户纠正。
§0 写过"动手前先读本文件"但靠自觉、不可靠;hook 每次 PPT 操作强制注入标准,不依赖 LLM 记得读。
2026-06-30 追加:编辑 PPT 时还必须记住视网膜年会稿的中文结果说明风格,不能只注入 COM 操作规则。
"""
import json, sys, os, re, time
from pathlib import Path

from paths import MEMORY_DIR

try:  # Windows python 默认 GBK,Claude Code 喂 UTF-8 → 强制 UTF-8 避免乱码
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

PPT_WORDING_DOC = MEMORY_DIR / 'preferences_pptx_wording.md'
PPT_HYGIENE_DOC = MEMORY_DIR / 'preferences_pptx_project_hygiene.md'

KEYWORDS = re.compile(
    r'(PowerPoint\.Application|SectionProperties|\.pptx|'
    r'\bPresentations\b|Slides\.(Add|Item)|\.AddPicture|\.TextFrame|'
    r'win32com|GetActiveObject|POWERPNT|'
    r'PPT|pptx|PPTX|slide|slides|deck|presentation|'
    r'幻灯片|演示文稿|封面|标题页|生信结果-YH|'
    r'汇报稿|讲稿|演讲稿|文字说明|正文说明|改页|编辑页)',
    re.IGNORECASE,
)


def extract_sections(path: Path, headings: list[str]) -> str:
    """Extract selected markdown sections until the next H2 heading."""
    if not path.exists():
        return ''
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except Exception:
        return ''

    selected: list[str] = []
    capture = False
    for line in lines:
        if line.startswith('## '):
            capture = line in headings
        if capture:
            selected.append(line)
    return '\n'.join(selected).strip()


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    event = data.get('hook_event_name', '')
    if event == 'UserPromptSubmit':
        text = data.get('prompt', '')
    elif event == 'PreToolUse':
        ti = data.get('tool_input', {}) or {}
        text = '\n'.join([
            str(ti.get('command', '')),
            str(ti.get('cmd', '')),  # Codex exec_command uses cmd, not command.
            str(ti.get('file_path', '')),
            str(ti.get('path', '')),
            str(ti.get('new_string', '') or ti.get('content', '') or ti.get('prompt', '')),
            json.dumps(ti, ensure_ascii=False)[:5000],
        ])
    else:
        sys.exit(0)

    if not text or not KEYWORDS.search(text):
        sys.exit(0)
    if not PPT_WORDING_DOC.exists():
        sys.exit(0)

    try:
        body = PPT_WORDING_DOC.read_text(encoding='utf-8')
    except Exception:
        sys.exit(0)

    hygiene = ''
    if PPT_HYGIENE_DOC.exists():
        try:
            hygiene = PPT_HYGIENE_DOC.read_text(encoding='utf-8')
        except Exception:
            hygiene = ''

    msg = (
        f"[ppt_standard_check] 检测到 PPT 文字/页面/备份操作(事件={event}),本次必须先读取并遵循 "
        f"preferences_pptx_wording.md ({len(body)} chars):\n\n"
        f"{body}\n\n"
        f"---\n"
        f"操作层另按 preferences_pptx_com.md 执行；先 attach 读取当前 PPT 实际页数、标题、文字和 Section，改完 Save 并导出检查。\n\n"
        f"[ppt_backup_housekeeping] 建备份前先读备份保留规则 ({len(hygiene)} chars) —— 单目录最多留 1~2 份语义清楚的回退备份,其他放系统临时目录、验收后即删,改完顺手清理本轮多余 backup_before_* 文件:\n\n"
        f"{hygiene}"
    )
    out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": msg}}
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
