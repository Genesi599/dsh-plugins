# -*- coding: utf-8 -*-
"""PreToolUse hook: 新增/修改 hook 脚本或 profile 的 cordis.patch.yml 时，查三处一致性。

Why（2026-11-18，同源第三次踩坑）：
  新增一个 hook 需要**三处齐改**才真正生效：
      ① hooks/<name>.py 文件存在
      ② dsh/plugins/reminders/plugin.js 的 SCRIPT_ALLOWLIST 登记
      ③ 每个在用的 profile 的 cordis.patch.yml 里 ai-agent-hub-reminders.config.scripts 列出
  少任何一处都是**静默失效**——不报错、不触发、白做一轮。三家都踩过：
      2026-11-06 会议主持 · 2026-11-18 本线（a8fe8502 批量补 4 个漏登）· 2026-11-18 B细胞
  静态检查器 `scripts/hooks_registry_check.py` 能查出来，但没人主动跑 —— 本 hook 在
  **写文件的那一刻**把它顶到眼前。

两个触发时点（2026-11-18 与会议主持定）：
  A. Write/Edit 目标在 `hooks/*.py`
       · 新增文件（文件尚不存在）且不在 SCRIPT_ALLOWLIST → 强提示「三处齐改」清单
       · 修改已有文件 → 放行（allowlist 里通常已有）
  B. Write/Edit 目标 `cordis.patch.yml`
       · 当场跑一次 hooks_registry_check.py，把当前不一致项列出来

不真拦截：DSH 的 PreToolUse 只能注入 additionalContext，拦不住写入。
所以做成「强提示 + 会跑检查器」，让 agent 在同一步里看到缺口。

防抖：同一 session 对同一目标文件 10 分钟只提示一次 —— 三处齐改是多步操作，
第一步（加文件）必然提示，不能因此把后续两步也卡住。

注意与 `hooks/file_search_reminder.py` 的分工：那个管搜索提速，这个管 hook 登记一致性。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

REPO = Path(__file__).resolve().parent.parent
PLUGIN_JS = REPO / 'dsh' / 'plugins' / 'reminders' / 'plugin.js'
CHECKER = REPO / 'scripts' / 'hooks_registry_check.py'
LINTER = REPO / 'scripts' / 'patch_yml_lint.mjs'
LOCK_DIR = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp')
DEBOUNCE_SEC = 600

NEW_HOOK_MSG = """【新增 hook 必须三处齐改，否则静默失效】

你正在**新建** `hooks/{name}`，但它没出现在 `dsh/plugins/reminders/plugin.js` 的
SCRIPT_ALLOWLIST 里。只加文件 = 不触发、不报错、白做一轮（2026-11-06 / 11-18 已踩三次）。

三处都要改：
  ① hooks/{name}                                        ← 你正在做的这步
  ② dsh/plugins/reminders/plugin.js 的 SCRIPT_ALLOWLIST  ← 加一行 '{name}'
  ③ 每个在用 profile 的 cordis.patch.yml
     `- id: ai-agent-hub-reminders` → `config: scripts:` 下补一项

   现存 profile：desktop（无 scripts 配置 → 用默认全量，无需改）、
                yh-daily（显式列表，必须手动加）、probe（显式列表）

改完自检（exit 0 = 三处一致）：
    python -X utf8 scripts/hooks_registry_check.py
"""

STRUCT_MSG = """【cordis.patch.yml 结构错误 · 写入前拦截】

{detail}

规则（scripts 段）：
  · 一行只写一个 `- xxx.py`
  · 同一列表内所有条目缩进一致（通常是 10 空格）
  · 不要顶格写条目

这类格式错误会让插件树加载失败——2026-11-20 实测 `dsh/profiles/yh-daily/cordis.patch.yml`
L273 被写成两项挤一行、L274 缩进 4 而非 10（`7f6dffd1` 修过同类事故但只修了一份）。
自检命令：
    node scripts/patch_yml_lint.mjs <file>
"""


PATCH_MSG = """【改 cordis.patch.yml · 当前 hook 登记状态】

检查器发现三处尚未一致（exit 1）：

{detail}

补齐规则：`scripts:` 段应覆盖 SCRIPT_ALLOWLIST 全集；
desktop 无 scripts 配置时用默认全量，属正常。
改完再跑：`python -X utf8 scripts/hooks_registry_check.py`
"""


def snapshot_running_state(path: Path) -> None:
    """记录本次读到的 profile patch 内 scripts 段条目。"""


def read_allowlist() -> set:
    try:
        text = PLUGIN_JS.read_text(encoding='utf-8', errors='replace')
    except Exception:
        return set()
    m = re.search(r'SCRIPT_ALLOWLIST\s*=\s*Object\.freeze\(\[(.*?)\]\)', text, re.S)
    if not m:
        return set()
    return set(re.findall(r"['\"]([^'\"]+\.py)['\"]", m.group(1)))


def debounce(key: str) -> bool:
    """True = 10 分钟内已提示过，跳过。"""
    safe = re.sub(r'[^A-Za-z0-9_.-]', '_', key)[-90:]
    p = LOCK_DIR / ('hub_hookgate_' + safe + '.stamp')
    try:
        if p.exists() and time.time() - p.stat().st_mtime < DEBOUNCE_SEC:
            return True
        p.write_text(str(int(time.time())), encoding='utf-8')
    except Exception:
        pass
    return False


def emit(msg: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": msg,
        }
    }, ensure_ascii=False))
    sys.exit(0)


def run_checker() -> tuple:
    """返回 (ok, detail)。"""
    if not CHECKER.exists():
        return True, ''
    try:
        r = subprocess.run([sys.executable, '-X', 'utf8', str(CHECKER)],
                           capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=20)
    except Exception as e:
        return True, '检查器执行失败：%s' % e
    if r.returncode == 0:
        return True, ''
    detail = '\n'.join(ln for ln in (r.stdout or '').splitlines() if '✗' in ln or 'profile:' in ln)
    return False, detail[:1200]


def run_structure_lint(content: str) -> tuple:
    """跑 scripts/patch_yml_lint.mjs 校验 YAML 结构（node 侧，避开 !!js 方言）。

    为什么不用 PyYAML：DSH 的 patch 用 `!!js` 自定标签（如 `workspaceRoot: !!js process.cwd()`），
    标准 schema 会因未知标签报错，把「方言问题」误报成「结构问题」。
    lint 只查能被机械判定的四类：一行多条目 / 缩进不一致 / 顶格项 / 条目后含额外内容。

    返回 (ok, detail)。
    """
    if not LINTER.exists():
        return True, ''
    node = shutil.which('node')
    if not node:
        return True, ''
    try:
        r = subprocess.run([node, str(LINTER), '--stdin'],
                           input=content, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=20)
    except Exception as e:
        return True, 'lint 执行失败：%s' % e
    if r.returncode == 0:
        return True, ''
    detail = '\n'.join(ln for ln in (r.stderr or '').splitlines() if ln.strip())[:900]
    return False, detail


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    if data.get('hook_event_name') != 'PreToolUse':
        sys.exit(0)

    tool = str(data.get('tool_name') or '').lower()
    if tool not in ('write', 'edit', 'multiedit', 'notebookedit', 'patch', 'apply_patch'):
        sys.exit(0)

    ti = data.get('tool_input') or {}
    if not isinstance(ti, dict):
        sys.exit(0)
    raw_path = str(ti.get('file_path') or ti.get('path') or ti.get('target_file') or '')
    if not raw_path:
        sys.exit(0)

    p = Path(raw_path)
    name = p.name
    session = str(data.get('session_id') or 'anon')

    # ── A. 新增 hooks/*.py
    is_hook = p.suffix == '.py' and p.parent.name == 'hooks'
    if is_hook:
        if p.exists():
            sys.exit(0)                      # 改已有 hook：不打扰
        allow = read_allowlist()
        if name in allow:
            sys.exit(0)                      # allowlist 已有（比如重建文件）
        if debounce('%s|%s' % (session, name)):
            sys.exit(0)
        emit(NEW_HOOK_MSG.format(name=name))

    # ── B. 改 cordis.patch.yml
    if name == 'cordis.patch.yml':
        if debounce('%s|%s' % (session, raw_path)):
            sys.exit(0)

        # ① 结构校验（#134）：优先校验即将写入的内容；Write 有完整 content，Edit 只有片段
        payload = str(ti.get('content') or ti.get('new_string') or '')
        struct_ok, struct_detail = (True, '')
        if payload:
            struct_ok, struct_detail = run_structure_lint(payload)
        else:
            # Edit 无完整内容时，检查磁盘上的现有文件（可能已被写坏）
            try:
                struct_ok, struct_detail = run_structure_lint(Path(raw_path).read_text(encoding='utf-8'))
            except Exception:
                pass
        if not struct_ok:
            emit(STRUCT_MSG.format(detail=struct_detail))

        # ② 三处一致性
        ok, detail = run_checker()
        if ok:
            sys.exit(0)                      # 三处一致：不打扰
        emit(PATCH_MSG.format(detail=detail))

    sys.exit(0)


if __name__ == '__main__':
    main()