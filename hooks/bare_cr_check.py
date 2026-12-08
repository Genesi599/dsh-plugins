# -*- coding: utf-8 -*-
"""PostToolUse hook: Edit/Write 后检查 memory/*.md 是否存在「孤立 CR」。

孤立 CR = b'\\r' 不后跟 b'\\n'。正常 LF/CRLF 文件的孤立 CR 计数为 0;唯一来源
是 Windows 路径反斜杠转义断裂(`\\report` → CR + `eport`,2026-09-10 胸腺报告
分支踩 4 次,含 commit 后才发现残留)。

Why: patch/write_file 的 JSON 参数把 `\\r`/`\\n`/`\\t` 组合解析成控制字符,写入
文件后路径断裂;写坏后 patch 再修 old_string 同样被转义,修复成本高。断裂特征
是机械可检测的字节模式,不是主观判断。

不在 memory 目录 / 非 .md / 文件不存在 / 无孤立 CR = exit 0 静默放行。
修法详见 memory/windows_path_escape_trap.md。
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


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)  # fail-open

    tool_input = data.get('tool_input', {}) or {}
    fp = tool_input.get('file_path', '')
    if not fp:
        sys.exit(0)

    try:
        p = Path(fp).resolve()
        memory_root = MEMORY_DIR.resolve()
        p.relative_to(memory_root)
    except (OSError, ValueError):
        sys.exit(0)

    if p.suffix.lower() != '.md' or not p.exists():
        sys.exit(0)

    try:
        raw = p.read_bytes()
    except Exception:
        sys.exit(0)

    bare_cr = raw.count(b'\r') - raw.count(b'\r\n')
    if bare_cr <= 0:
        sys.exit(0)

    msg = (
        f"[bare_cr_check] {p.name} 含 {bare_cr} 个孤立 CR(\\r 后不跟 \\n) —— "
        f"极可能是 Windows 路径反斜杠转义断裂(如 `\\report` 被转成回车)。"
        f"请立即修复:优先正斜杠路径/双反斜杠,已断裂用 python 按 bytes 精确替换,"
        f"commit 后用 `git show HEAD:<file>` 验证 blob。详见 "
        f"memory/windows_path_escape_trap.md。"
    )
    sys.stderr.write(msg + '\n')
    sys.exit(2)


if __name__ == '__main__':
    main()
