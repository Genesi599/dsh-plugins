# -*- coding: utf-8 -*-
"""PreToolUse hook: 拦截会把 memory/*.md 推超 22000 字符的写入。

与 PostToolUse 的 memory_size_check.py(写完提醒)配合:本脚本在写入发生前
预演结果,超限即拒绝,从源头消灭"拆了又涨"(providers 2026-10-12 拆后 12 天
又涨回 24.7k 的教训)。预演方式:
- Write    :新内容直接是 tool_input.content
- Edit     :对现内容做 old_string→new_string 替换(replace_all 才全换,否则第一处)
- MultiEdit:按序应用 edits

放行条件(满足其一):
- 目标不在 memory 目录 / 不是 .md
- 写后长度 ≤ LIMIT(22000)
- 写后 > LIMIT 但 ≤ 写前(正在给超限文件瘦身/拆分,不拦)

拦截:stderr 给超限量与拆分指引,exit 2(原生 block-with-reason 路径,
Claude Code / ZCode dispatcher 均支持)。预演失败(old_string 不在文中、
字段缺失等)一律放行,交给工具自身的报错。

Codex/Hermes 侧编辑以原始 patch 形式暴露,无法可靠预演,不接本脚本,
继续走 PostToolUse 的 memory_size_check 兜底。
"""
import json
import sys
from pathlib import Path

from paths import MEMORY_DIR

try:  # hook stdin/stdout/stderr 强制 UTF-8(Windows python 默认 GBK)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

LIMIT = 22000


def apply_edit(text, old, new, replace_all):
    if old not in text:
        return None
    return text.replace(old, new) if replace_all else text.replace(old, new, 1)


def simulate(data, cur):
    """返回写后全文;无法可靠预演时返回 None(放行)。"""
    ti = data.get('tool_input') or {}
    if not isinstance(ti, dict):
        return None
    if isinstance(ti.get('content'), str):  # Write
        return ti['content']
    edits = ti.get('edits')
    if isinstance(edits, list):  # MultiEdit
        result = cur
        for e in edits:
            if not isinstance(e, dict):
                return None
            result = apply_edit(result, e.get('old_string') or '',
                                e.get('new_string') or '',
                                bool(e.get('replace_all')))
            if result is None:
                return None
        return result
    if isinstance(ti.get('old_string'), str):  # Edit
        return apply_edit(cur, ti['old_string'], ti.get('new_string') or '',
                          bool(ti.get('replace_all')))
    return None


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    ti = data.get('tool_input') or {}
    fp = ti.get('file_path', '') if isinstance(ti, dict) else ''
    if not fp:
        sys.exit(0)

    try:
        p = Path(fp).resolve()
        p.relative_to(MEMORY_DIR.resolve())
    except (ValueError, OSError):
        sys.exit(0)
    if p.suffix.lower() != '.md':
        sys.exit(0)

    cur = ''
    if p.exists():
        try:
            cur = p.read_text(encoding='utf-8', errors='replace')
        except Exception:
            sys.exit(0)
    old_len = len(cur)

    result = simulate(data, cur)
    if result is None:
        sys.exit(0)
    new_len = len(result)

    if new_len <= LIMIT or new_len <= old_len:
        sys.exit(0)

    sys.stderr.write(
        f"[memory_size_gate] 拒绝写入:{p.name} 将变为 {new_len:,} 字符"
        f"(现 {old_len:,},上限 {LIMIT})。不要往本文件继续追加——"
        f"把要写的内容放进同家族前缀的专题卫星 .md(带 frontmatter),"
        f"原文件对应位置留一行指针(> **主题** → 见 [新文件](新文件.md)),"
        f"再同步 index_*.md / MEMORY.md。正在拆分瘦身(写后不大于写前)不受拦。\n"
    )
    sys.exit(2)


if __name__ == '__main__':
    main()
