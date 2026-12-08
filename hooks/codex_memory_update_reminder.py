# -*- coding: utf-8 -*-
"""Codex wrapper for memory_update_reminder.py.

The shared hook already speaks the Claude hook JSON shape. This wrapper only
normalizes Windows stdio encoding before delegating, then appends a Codex-only
clarification that "memory" means the Claude shared memory bank.
"""
import contextlib
import io
import json
import re
import runpy
import sys
from pathlib import Path

from paths import MEMORY_DIR, SKILLS_DIR

CODEX_MEMORY_TARGET_NOTE = f"""【Codex 记忆目标澄清】

本轮若需要写 `memory` / `记忆`,目标是 AI-Agent-Hub 的跨模型共享记忆:
`{MEMORY_DIR.as_posix()}/`

不是 Codex 自己的 `$env:USERPROFILE/.codex/memories/`。除非用户明确说"Codex 记忆",否则按共享记忆库规则更新对应专题文件并同步 `MEMORY.md` 索引。"""

HUMANIZER_REPORT_NOTE = f"""【报告/PPT 文字去 AI 味 · humanizer-zh】

本轮涉及报告、PPT、slide、汇报稿、讲稿、图注或正文输出时,交付任何可见文字前必须使用 `humanizer-zh`:
`{(SKILLS_DIR / "humanizer-zh" / "SKILL.md").as_posix()}`

执行要求:先读取该 skill,再处理 slide body、speaker notes、报告正文、标题、图题图注和总结性文字。删除 AI 腔、宣传腔、三段式套话、过度连接词、破折号堆砌、粗体标题列表和空泛总结;保留科学事实、术语、数字、分组和证据层级。最终成品里不要写"已使用 humanizer-zh"。"""

REPORT_STRONG_SIGNALS = re.compile(
    r"(PPT|pptx|PowerPoint|slide|slides|deck|presentation|幻灯片|汇报|讲稿|speaker notes|演讲稿)",
    re.IGNORECASE,
)
REPORT_TEXT_SIGNALS = re.compile(
    r"(report|REPORT\.md|报告|结果报告|图注|caption|正文|文案|摘要|abstract|manuscript|稿件|poster|海报)",
    re.IGNORECASE,
)
OUTPUT_ACTION_SIGNALS = re.compile(
    r"(写|输出|生成|改|修改|润色|整理|做|制作|撰写|补|放到|列在|说明|总结|汇总|更新|编辑|polish|rewrite|write|make|create)",
    re.IGNORECASE,
)


def should_trigger_humanizer(raw_input: str) -> bool:
    try:
        data = json.loads(raw_input or "{}")
    except json.JSONDecodeError:
        return False

    if data.get("hook_event_name") != "UserPromptSubmit":
        return False

    prompt = str(data.get("prompt") or "")
    if not prompt:
        return False

    if REPORT_STRONG_SIGNALS.search(prompt):
        return True
    return bool(REPORT_TEXT_SIGNALS.search(prompt) and OUTPUT_ACTION_SIGNALS.search(prompt))


def append_context_notes(output: str, extra_notes: list[str]) -> str:
    text = output.strip()
    if not text and not extra_notes:
        return output

    if text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return output
    else:
        data = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": "",
            }
        }

    hook_output = data.get("hookSpecificOutput")
    if not isinstance(hook_output, dict):
        return output

    context = hook_output.get("additionalContext")
    notes = list(extra_notes)
    if isinstance(context, str) and context:
        notes.insert(0, CODEX_MEMORY_TARGET_NOTE)
    if not notes:
        return json.dumps(data, ensure_ascii=False) + "\n"

    hook_output["additionalContext"] = (
        f"{context}\n\n" + "\n\n".join(notes)
        if isinstance(context, str) and context
        else "\n\n".join(notes)
    )
    return json.dumps(data, ensure_ascii=False) + "\n"


def exit_code_from(exc: SystemExit) -> int:
    if exc.code is None:
        return 0
    if isinstance(exc.code, int):
        return exc.code
    return 1


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    raw_input = sys.stdin.read()
    extra_notes = []
    if should_trigger_humanizer(raw_input):
        extra_notes.append(HUMANIZER_REPORT_NOTE)

    script = Path(__file__).with_name("memory_update_reminder.py")
    buffer = io.StringIO()
    code = 0
    original_stdin = sys.stdin
    sys.stdin = io.StringIO(raw_input)
    with contextlib.redirect_stdout(buffer):
        try:
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as exc:
            code = exit_code_from(exc)
        finally:
            sys.stdin = original_stdin

    sys.stdout.write(append_context_notes(buffer.getvalue(), extra_notes))
    sys.exit(code)


if __name__ == "__main__":
    main()
