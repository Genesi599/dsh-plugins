# -*- coding: utf-8 -*-
"""PostToolUse hook: Edit/Write 后检查 LLM_textbook/Claude/*.md ≤ 22000 chars。
超了 exit 2 + stderr → Claude 看到 system reminder,强制提醒拆专题。

Why: CLAUDE.md 硬规则 — Read 单页 25k token 强制截断,memory 文件超 22000 chars
后半内容看不见 = 记忆等于没加载。光靠"Claude 自己估"会漏,机制化兜底。

不在 memory 目录的文件 / 非 .md / 文件大小 ≤ 22000 = exit 0 静默放行。
"""
import json, sys

from paths import MEMORY_DIR

try:  # hook stdin/stdout/stderr 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

LIMIT = 22000
def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    tool_input = data.get('tool_input', {}) or {}
    fp = tool_input.get('file_path', '')
    if not fp:
        sys.exit(0)

    try:
        p = Path(fp).resolve()
        memory_root = MEMORY_DIR.resolve()
    except OSError:
        sys.exit(0)

    try:
        p.relative_to(memory_root)
    except ValueError:
        sys.exit(0)

    if p.suffix.lower() != '.md':
        sys.exit(0)
    if not p.exists():
        sys.exit(0)

    try:
        text = p.read_text(encoding='utf-8', errors='replace')
    except Exception:
        sys.exit(0)

    n = len(text)
    if n <= LIMIT:
        sys.exit(0)

    msg = (
        f"[memory_size_check] {p.name} = {n:,} chars,超 {LIMIT} 硬上限 "
        f"({n - LIMIT:,} 字符超额)。Read 工具单页 25k token 会截断 → 后半看不见 = "
        f"记忆未完整加载。CLAUDE.md 硬规则:**立刻拆专题** — 切出独立专题 .md,"
        f"在 MEMORY.md 加索引,原文件留指针。先做拆分再继续下一步。"
    )
    sys.stderr.write(msg + '\n')
    sys.exit(2)


if __name__ == '__main__':
    main()
