#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""黑板自动压缩 hook（SessionStart）。

规则来源：用户 2026-12-05「黑板超出体积上限……这个你自动做呀，不要问我，写成 hook」。

背景：`.hub/projects/<项目>/board.md` 有 22000 bytes 硬上限。超了之后
`### <线名>` 新增条目写不进去，任务线就掉线（tasks.json 投影也跟着丢）。
之前每轮都要人肉判断「超了要不要压」，用户明确要求自动化。

**权限边界（2026-12-05 首次运行踩过）**：这个 hook 是全局的，但黑板属于各项目。
第一版遍历了 `.hub/projects/*/board.md`，一次性压了 9 个项目的黑板（Tiddlywiki 缩了
45 条），属跨项目越权，已全部回滚。现在**只处理配置里 projects 白名单**列出的项目，
默认 `["应用开发"]`。别的项目要自动压缩，由各自的 agent 在自己项目里加名字。

配置：同目录 `board_size_compact.json`，形如 `{"projects": ["应用开发", "PrimCell"]}`；
文件不存在时用默认值。

策略（保守，只动已完成条目）：
  1. 只处理 `## 任务线` 段；其它段（进行中条目 / 约定）原样保留。
  2. 只压缩 `- 状态:` 为 done / archived / blocked 的线，**active 一律不动**。
  3. 压缩 = 保留 `### 标题` + `- 状态:` + 截断到 200 字的 `- 结论:`，丢掉过程描述。
  4. 压完仍超限，就把最旧的已完成线整条挪进 `board-archive.md`（同目录）。
  5. 写回前存 `board.md.bak-<时间戳>`。

输出：命中压缩时打印 hookSpecificOutput.additionalContext，告知压缩了多少条、
前后体积，提醒「新增任务线用压缩后的空间写」。
不超限时静默 exit 0。
"""
from __future__ import annotations

import glob
import io
import json
import os
import re
import sys
import time

LIMIT = 22000          # 硬上限（bytes）
TARGET = 19000         # 压缩目标，留 ~3000 余量给新增条目
SECTION_HEADER = '## 任务线'
DONE_STATES = ('done', 'archived', 'blocked')
KEEP_CONCLUSION = 200  # 压缩后结论保留字符数

# 一行可能漏写结论/状态，务必宽松匹配
RE_LINE = re.compile(r'^###\s+(.+?)\s*$')
RE_STATE = re.compile(r'^\s*-\s*状态\s*[:：]\s*(\S+)')
RE_CONCL = re.compile(r'^\s*-\s*结论\s*[:：]\s*(.*)$')
RE_GOAL = re.compile(r'^\s*-\s*目标\s*[:：]\s*(.*)$')
RE_ID = re.compile(r'^\s*-\s*id\s*[:：]\s*(\S+)')


def utf8len(s: str) -> int:
    return len(s.encode('utf-8'))


DEFAULT_PROJECTS = ['应用开发']


def allowed_projects() -> list[str]:
    """读白名单；没有配置文件就用默认值。"""
    cfg = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'board_size_compact.json')
    try:
        if os.path.exists(cfg):
            j = json.loads(io.open(cfg, encoding='utf-8').read())
            names = j.get('projects')
            if isinstance(names, list) and names:
                return [str(x) for x in names]
    except Exception:
        pass
    return list(DEFAULT_PROJECTS)


def projects_boards() -> list[str]:
    """白名单里各项目的 board.md（绝对路径），不越界碰别人的黑板。"""
    hub = os.environ.get('AI_AGENT_HUB', r'C:\Users\yh109\Documents\GitHub\AI-Agent-Hub')
    out = []
    for name in allowed_projects():
        p = os.path.join(hub, '.hub', 'projects', name, 'board.md')
        if os.path.exists(p):
            out.append(p)
    return out


def split_lines_block(block_lines: list[str]) -> tuple[str, dict, list[str]]:
    """把一条任务线的正文拆成 (标题, 字段, 其它行)。"""
    title = ''
    fields: dict[str, str] = {}
    others: list[str] = []
    for ln in block_lines:
        m = RE_LINE.match(ln)
        if m and not title:
            title = m.group(1).strip()
            continue
        m = RE_STATE.match(ln)
        if m:
            fields['state'] = m.group(1).strip().lower()
            continue
        m = RE_CONCL.match(ln)
        if m:
            fields['conclusion'] = m.group(1).strip()
            continue
        m = RE_GOAL.match(ln)
        if m:
            fields['goal'] = m.group(1).strip()
            continue
        m = RE_ID.match(ln)
        if m:
            fields['id'] = m.group(1).strip()
            continue
        if ln.strip():
            others.append(ln)
    return title, fields, others


def compact_board(text: str) -> tuple[str, int]:
    """返回 (压缩后文本, 压缩条数)。"""
    lines = text.split('\n')

    # 找 `## 任务线` 段边界
    start = None
    end = len(lines)
    for i, ln in enumerate(lines):
        if ln.strip().startswith(SECTION_HEADER):
            start = i + 1
            break
    if start is None:
        return text, 0
    for i in range(start, len(lines)):
        if re.match(r'^##\s', lines[i]):
            end = i
            break

    seg = lines[start:end]

    # 按 `### ` 切块（块首行含 ### 之前的前导内容单独保留）
    blocks: list[list[str]] = []
    preamble: list[str] = []
    cur: list[str] | None = None
    for ln in seg:
        if RE_LINE.match(ln):
            if cur is not None:
                blocks.append(cur)
            cur = [ln]
        elif cur is None:
            preamble.append(ln)
        else:
            cur.append(ln)
    if cur is not None:
        blocks.append(cur)

    compacted = 0
    new_blocks: list[list[str]] = []
    for blk in blocks:
        title, fields, others = split_lines_block(blk)
        state = fields.get('state', '')
        body_bytes = utf8len('\n'.join(blk))
        if state in DONE_STATES and body_bytes > 400:
            concl = fields.get('conclusion', '')
            if len(concl) > KEEP_CONCLUSION:
                concl = concl[:KEEP_CONCLUSION].rstrip() + '…'
            rebuilt = ['### ' + title, '- 状态: ' + state]
            if fields.get('id'):
                rebuilt.insert(1, '- id: ' + fields['id'])
            if concl:
                rebuilt.append('- 结论: ' + concl.replace('\n', ' '))
            if utf8len('\n'.join(rebuilt)) < body_bytes:
                new_blocks.append(rebuilt)
                compacted += 1
                continue
        new_blocks.append(blk)

    if not compacted:
        return text, 0

    out_seg: list[str] = list(preamble)
    for blk in new_blocks:
        out_seg.extend(blk)
    new_lines = lines[:start] + out_seg + lines[end:]
    return '\n'.join(new_lines), compacted


def archive_oldest(text: str, need_bytes: int, arch_path: str) -> tuple[str, int]:
    """压缩后仍超限：把最旧的已完成线整条挪进 archive 文件。"""
    lines = text.split('\n')
    start = None
    end = len(lines)
    for i, ln in enumerate(lines):
        if ln.strip().startswith(SECTION_HEADER):
            start = i + 1
            break
    if start is None:
        return text, 0
    for i in range(start, len(lines)):
        if re.match(r'^##\s', lines[i]):
            end = i
            break

    seg = lines[start:end]
    blocks: list[list[str]] = []
    preamble: list[str] = []
    cur: list[str] | None = None
    for ln in seg:
        if RE_LINE.match(ln):
            if cur is not None:
                blocks.append(cur)
            cur = [ln]
        elif cur is None:
            preamble.append(ln)
        else:
            cur.append(ln)
    if cur is not None:
        blocks.append(cur)

    moved: list[list[str]] = []
    freed = 0
    keep: list[list[str]] = []
    for blk in blocks:
        _t, fields, _o = split_fields_safe(blk)
        if freed < need_bytes and fields.get('state', '') in DONE_STATES:
            moved.append(blk)
            freed += utf8len('\n'.join(blk))
        else:
            keep.append(blk)

    if not moved:
        return text, 0

    out_seg: list[str] = list(preamble)
    for blk in keep:
        out_seg.extend(blk)
    new_text = '\n'.join(lines[:start] + out_seg + lines[end:])

    header = '\n\n## 归档（自动压缩移出，2026-12-05 起）\n\n'
    with io.open(arch_path, 'a', encoding='utf-8', newline='\n') as f:
        if os.path.getsize(arch_path) == 0 if os.path.exists(arch_path) else True:
            f.write('# 任务线归档\n\n由 board_size_compact.py 自动移出。需要时可整条粘回 board.md。\n')
        for blk in moved:
            f.write('\n' + '\n'.join(blk) + '\n')
    return new_text, len(moved)


def split_fields_safe(blk: list[str]) -> tuple[str, dict, list[str]]:
    try:
        return split_lines_block(blk)
    except Exception:
        return '', {}, blk


THROTTLE_SEC = 600  # 同一台机 10 分钟内只扫一次，避免每轮都读文件


def _throttled() -> bool:
    """节流：True 表示本次应跳过。"""
    try:
        hub = os.environ.get('AI_AGENT_HUB',
                             r'C:\Users\yh109\Documents\GitHub\AI-Agent-Hub')
        logs = os.path.join(hub, '.hub', 'logs')
        os.makedirs(logs, exist_ok=True)
        stamp = os.path.join(logs, 'board_size_compact.last')
        now = time.time()
        if os.path.exists(stamp):
            try:
                last = float(io.open(stamp).read().strip() or 0)
                if now - last < THROTTLE_SEC:
                    return True
            except Exception:
                pass
        io.open(stamp, 'w').write(str(now))
        return False
    except Exception:
        return False


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding='utf-8', errors='replace')
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

    try:
        sys.stdin.read()  # 消费 stdin，避免上游写满阻塞
    except Exception:
        pass

    if _throttled():
        sys.exit(0)

    reports: list[str] = []
    for board in projects_boards():
        try:
            raw = io.open(board, encoding='utf-8').read()
        except Exception:
            continue
        before = utf8len(raw)
        if before <= LIMIT:
            continue

        try:
            stamp = time.strftime('%Y%m%d-%H%M%S')
            bak = board + '.bak-' + stamp
            io.open(bak, 'w', encoding='utf-8', newline='\n').write(raw)

            text, n_compact = compact_board(raw)
            arch = os.path.join(os.path.dirname(board), 'board-archive.md')
            sz = utf8len(text)
            n_arch = 0
            if sz > TARGET and os.path.exists(os.path.dirname(board)):
                text, n_arch = archive_oldest(text, sz - TARGET, arch)
            sz2 = utf8len(text)
            if sz2 >= before:
                continue
            io.open(board, 'w', encoding='utf-8', newline='\n').write(text)
            rel = os.path.basename(os.path.dirname(board))
            reports.append(
                '%s: %d → %d bytes（压缩 %d 条已完成线，归档 %d 条）'
                % (rel, before, sz2, n_compact, n_arch)
            )
        except Exception as exc:
            sys.stderr.write('[board_size_compact] %s 处理失败: %s\n' % (board, exc))

    if not reports:
        sys.exit(0)

    ctx = (
        '【黑板自动压缩 · board_size_compact】\n'
        '检测到 board.md 超过 %d bytes 硬上限，已自动压缩已完成条目（active 线未动）：\n%s\n'
        '新增任务线直接写即可，空间已腾出。压缩规则：只压 done/archived/blocked，'
        '保留标题 + 状态 + 结论前 %d 字；仍超限则整条移入同目录 board-archive.md。'
        % (LIMIT, '\n'.join('  - ' + r for r in reports), KEEP_CONCLUSION)
    )
    print(json.dumps({
        'hookSpecificOutput': {
            'hookEventName': 'SessionStart',
            'additionalContext': ctx,
        }
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()