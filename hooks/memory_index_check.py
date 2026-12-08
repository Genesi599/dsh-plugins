# -*- coding: utf-8 -*-
"""memory 索引一致性检查器(孤儿/未入索引/重复段落/计数漂移)。

背景:2026-10-24 全库整理时手工查出 5 个孤儿文件、MEMORY.md 条目数全错
(写 24 实际 27)、preferences.md 双份重复条目——全部靠运气发现。本脚本把
这四类漂移机械兜住(对应 core_rules.md #6 第一档"机械校验")。

检查项:
1. 孤儿(ERROR):非索引 .md 没有被任何 index_*.md / MEMORY.md / 其他
   memory 文件按文件名引用 → 完全不可达,exit 2。
2. 未入索引(WARN):仅被父文件指针引用、不在任何 index → 路由缺口,
   MEMORY.md 索引关键词搜不到。
3. 跨文件重复行(WARN):归一化后 ≥60 字符的完全相同行出现 ≥2 处
   (同文件重复也算);排除索引行/表格行/frontmatter 字段行。
4. 计数漂移(WARN):MEMORY.md 里 "— N 条" 与对应 index_*.md 实际
   链接数不一致。

用法:
  python hooks/memory_index_check.py          # 全量报告(人读)
  python hooks/memory_index_check.py --hook   # hook 模式:仅当有孤儿/计数
                                              # 漂移时输出 additionalContext,
                                              # 干净则静默(SessionStart 挂载用)
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from paths import MEMORY_DIR

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

INDEX_NAMES = {'MEMORY.md', 'CLAUDE.md'}
DUP_MIN_CHARS = 60
# 索引条目行 / 表格行 / frontmatter 字段行 / 纯链接行:结构性行,重复属正常
SKIP_DUP_LINE = re.compile(r'^\s*(?:[-*+]\s*\[|\||#|(?:name|description|type|metadata)\s*:|>)')


def load_files():
    texts = {}
    for p in sorted(MEMORY_DIR.glob('*.md')):
        try:
            texts[p.name] = p.read_text(encoding='utf-8', errors='replace')
        except Exception:
            texts[p.name] = ''
    return texts


def is_index(name):
    return name.startswith('index_') or name in INDEX_NAMES


def check_orphans(texts):
    errors, warns = [], []
    for name in texts:
        if is_index(name):
            continue
        ref_by = [g for g, t in texts.items()
                  if g != name and name in t]
        if not ref_by:
            errors.append(name)
        elif not any(is_index(g) for g in ref_by):
            warns.append(f"{name}(仅父文件引用: {ref_by[0]})")
    return errors, warns


def check_duplicates(texts):
    seen = defaultdict(list)  # line -> [(file, lineno)]
    for name, text in texts.items():
        for i, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if len(s) < DUP_MIN_CHARS or SKIP_DUP_LINE.match(s):
                continue
            seen[s].append((name, i))
    return {line: locs for line, locs in seen.items() if len(locs) >= 2}


def check_counts(texts):
    memory_md = texts.get('MEMORY.md', '')
    drifts = []
    for m in re.finditer(r'\((index_[a-z]+\.md)\)\s*[—-]\s*(\d+)\s*条', memory_md):
        idx, claimed = m.group(1), int(m.group(2))
        actual = len(re.findall(r'\]\([^)]+\.md\)', texts.get(idx, '')))
        if actual != claimed:
            drifts.append(f"{idx}: MEMORY.md 写 {claimed} 条,实际 {actual} 条")
    return drifts


def main():
    hook_mode = '--hook' in sys.argv[1:]
    texts = load_files()

    errors, not_indexed = check_orphans(texts)
    dups = check_duplicates(texts)
    drifts = check_counts(texts)

    if hook_mode:
        # SessionStart 注入只报"必须修"的项(孤儿+计数漂移);警告类自查
        if errors or drifts:
            parts = []
            if errors:
                parts.append('孤儿文件(无任何引用,不可达): ' + ', '.join(errors))
            if drifts:
                parts.append('MEMORY.md 条目数漂移: ' + '; '.join(drifts))
            print(json.dumps({
                'additionalContext':
                    '[memory_index_check] ' + ' | '.join(parts) +
                    ' — 修复后跑 python hooks/memory_index_check.py 复核'
            }, ensure_ascii=False))
        sys.exit(0)

    print(f'== memory_index_check({len(texts)} 个 .md)==')
    if errors:
        print(f'[ERROR] 孤儿文件 {len(errors)} 个:')
        for e in errors:
            print('  ', e)
    else:
        print('[OK] 孤儿 0')
    if not_indexed:
        print(f'[WARN] 未入索引(仅父文件引用){len(not_indexed)} 个:')
        for w in not_indexed:
            print('  ', w)
    if dups:
        print(f'[WARN] 跨文件重复行 {len(dups)} 组(前 10):')
        for line, locs in list(dups.items())[:10]:
            where = ', '.join(f'{f}:{i}' for f, i in locs)
            print(f'  {where}\n    {line[:80]}…')
    else:
        print('[OK] 无重复行')
    if drifts:
        print('[WARN] 计数漂移:')
        for d in drifts:
            print('  ', d)
    else:
        print('[OK] MEMORY.md 条目数与实际一致')

    sys.exit(2 if errors else 0)


if __name__ == '__main__':
    main()
