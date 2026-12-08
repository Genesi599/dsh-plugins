# -*- coding: utf-8 -*-
"""Codex wrapper for session_memory_check.py.

Keep the shared Claude hook untouched while making Codex's piped stdio behave
as UTF-8 on Windows. The wrapper also appends a Codex-specific clarification:
all "memory" instructions refer to the manually maintained Claude shared memory
bank, not Codex's own generated memories.
"""
import contextlib
import io
import json
import runpy
import sys
from pathlib import Path

from paths import MEMORY_DIR

CODEX_MEMORY_TARGET_NOTE = f"""【Codex 记忆目标澄清】

本 hook 里所有 `memory` / `记忆` / `写进 memory` 都指 AI-Agent-Hub 的跨模型共享记忆:
`{MEMORY_DIR.as_posix()}/`

不是 Codex 自己的 `$env:USERPROFILE/.codex/memories/`。除非用户明确说"Codex 记忆",否则读记忆、写记忆、拆分 memory 文件、同步 `MEMORY.md` 索引,都只操作这套共享记忆库。"""


def append_codex_note(output: str) -> str:
    text = output.strip()
    if not text:
        return output
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return output

    hook_output = data.get("hookSpecificOutput")
    if not isinstance(hook_output, dict):
        return output

    context = hook_output.get("additionalContext")
    hook_output["additionalContext"] = (
        f"{context}\n\n{CODEX_MEMORY_TARGET_NOTE}"
        if isinstance(context, str) and context
        else CODEX_MEMORY_TARGET_NOTE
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

    script = Path(__file__).with_name("session_memory_check.py")
    buffer = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(buffer):
        try:
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as exc:
            code = exit_code_from(exc)

    sys.stdout.write(append_codex_note(buffer.getvalue()))
    sys.exit(code)


if __name__ == "__main__":
    main()
