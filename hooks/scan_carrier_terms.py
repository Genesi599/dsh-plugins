# -*- coding: utf-8 -*-
"""全载体术语/基因符号一致性扫描（报告 + deck + 表格脚本 + 图脚本）。

为什么要有这个：2026-12-05 杨航连着纠正了五次同一类问题——
「双阳」说法怪、小鼠基因符号被写成大写、改一处忘了另几处。
每次都是他说一句我改一处，没系统扫过。这个脚本把「一处改、全载体同改」变成可执行的检查。

用法：
    <python> -X utf8 hooks/scan_carrier_terms.py <报告项目目录> [--strict]

扫描对象（自动发现）：
    REPORT.md、`build_*.py`（deck 构建脚本）、`scripts/*.py`（表格/作图脚本）、
    `report_figs/*.md`（图 sidecar）、`figs/*.txt` 之类纯文本

检查项：
    1. 「双阳」「double-positive」——应改成「ABC 类 B 细胞」「同时表达 X 与 Y」
    2. 小鼠语境里出现全大写小鼠基因（FCRL5/ZEB2/ITGAX/FCER2… 与 小鼠/鼠/mouse 同句）
    3. 「板块」「口径」「边界」「可测代理」等内部行话
    4. 元话语开头（本节交代／这一节我要说明）

退出码：0 = 干净；1 = 有命中（--strict 时必须修完才能交付）。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# 需要纳入扫描的文本载体（相对项目目录的 glob）
CARRIER_GLOBS = (
    "REPORT.md",
    "build_*.py",
    "scripts/*.py",
    "report_figs/*.md",
    "figs/*.md",
    "*.md",
)

# 1) 说法类：不该出现在可见文字里的词
BANNED = {
    "双阳": "改用「ABC 类 B 细胞」或「同时表达 X 与 Y」",
    "double-positive": "改用 ABC-like / co-expressing",
    "板块": "改用「组织」「25 个点」",
    "可测代理": "改用「以…占比衡量」",
    "本节交代": "删掉元话语，直接写事实",
    "这一节我要说明": "删掉元话语，直接写事实",
    "取舍": "改用「结果」「文献证据」「保留与排除」",
    "六级判定": "改用「筛选标准」「六项条件」",
    "口径": "改用「判定标准」或直接说事实",
    "为什么看": "副标题用陈述句，不写问句",
}

# 2) 小鼠基因符号：人全大写、鼠首字母大写其余小写
HUMAN_UP = ("FCRL5", "ZEB2", "ITGAX", "TBX21", "FCER2", "CR2", "MS4A1")
MOUSE_CTX = re.compile(r"小鼠|鼠|mouse|Mouse")

# 3) 内部行话（可见文字里不该有；出现在备注里可以放过）
JARGON = ("边界",)

# 可见正文里不该有的「标签：」前缀（成雪峰样例从不用这种格式）
LABEL_PREFIX = re.compile(r"(?:目的|定义|数据|方法|结果|筛选标准|文献证据|取舍|说明|意义)[：:]")


def carriers(root: Path) -> list[Path]:
    seen: list[Path] = []
    for pat in CARRIER_GLOBS:
        for p in root.glob(pat):
            if p.is_file() and p not in seen and p.suffix in (".md", ".py", ".txt"):
                seen.append(p)
    return sorted(seen)


def scan_file(p: Path) -> list[tuple[int, str, str]]:
    """返回 [(行号, 问题, 原文片段)]。"""
    hits: list[tuple[int, str, str]] = []
    try:
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception as exc:  # noqa: BLE001
        return [(0, f"读取失败：{exc}", "")]

    for i, line in enumerate(lines, 1):
        for word, advice in BANNED.items():
            if word in line:
                hits.append((i, f"「{word}」{advice}", line.strip()[:110]))
        for sym in HUMAN_UP:
            if sym in line and MOUSE_CTX.search(line):
                # 同一行既有小鼠语境又有全大写符号 → 提醒核对大小写
                hits.append((i, f"小鼠语境里的 {sym} 应为小写（{sym.capitalize()}）", line.strip()[:110]))
        for j in JARGON:
            if j in line:
                hits.append((i, f"内部行话「{j}」→ 换学术通用词", line.strip()[:110]))
        if LABEL_PREFIX.search(line):
            hits.append((i, "「标签：」前缀→ 改成整句陈述（成雪峰风格）", line.strip()[:110]))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", help="报告项目目录")
    ap.add_argument("--strict", action="store_true", help="有命中即非零退出")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"目录不存在：{root}")
        return 2

    files = carriers(root)
    total = 0
    print(f"扫描 {len(files)} 个载体文件：{root}")
    for p in files:
        hits = scan_file(p)
        if not hits:
            continue
        total += len(hits)
        print(f"\n[{p.relative_to(root)}]  {len(hits)} 处")
        for ln, problem, snippet in hits:
            print(f"   L{ln}: {problem}")
            if snippet:
                print(f"        {snippet}")

    print(f"\n命中合计 {total} 处（遍历 {len(files)} 个文件）")
    if total:
        print("提示：备注/讲者备注里的命中可以保留，可见文字里的必须改成学术通用表述。")
    return 1 if (total and args.strict) else 0


if __name__ == "__main__":
    raise SystemExit(main())