#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""PreToolUse hook：新建绘图脚本时必须声明来源，并校验是否真的在源脚本上改。

Why（2026-12-03 侯彭姣项目实际翻车）：
  用户给了骨髓项目的定位组合图当模板，说「不应该是这样的图吗」。我找到了源脚本
  `proteome_hc_atlas/main.py`，**只读了其中一个函数**，然后从头写了一个新脚本——
  版面、引线、锚点系统全部自己重造，结果连线交叉、比例不对，被用户指出
  「连线和版面跟原版也不一样」。
  根因不是不知道规则（memory 和 hook 里都有「仿照某图就改源码」），而是
  **找到了源码 ≠ 在源码上改**，没有任何机制检查这件事。

机制（三级）：
  1. 新建绘图脚本必须有 `# SOURCE:` 声明，否则 deny
  2. SOURCE 指向的文件必须存在，否则 deny
  3. SOURCE 存在时，比对**函数名/常量名重合度**：低于阈值说明大概率是重写，deny
     —— 这条是关键，能识破「声称改源码但实际重写」

豁免：
  - `# SOURCE: original` 明确声明是全新图（无参考），放行
  - 非绘图脚本（文件名/路径不匹配绘图特征）不检查
  - 修改已有文件（Edit）不检查，只管新建

输出：deny 时返回 permissionDecision=deny，reason 里写明怎么做。
"""
import ast
import json
import re
import sys
from pathlib import Path

# 文件路径/名看起来像绘图脚本
FIGURE_HINT = re.compile(
    r"(figure|figures|fig_|_fig|panel|plot|chart|schematic)", re.I)

# 头部注释区（前 40 行）里找 SOURCE 声明
SOURCE_DECL = re.compile(
    r"^#\s*SOURCE\s*[:：]\s*(.+?)\s*$", re.I | re.M)

ORIGINAL_MARKS = {"original", "none", "new", "原创", "全新"}

MIN_OVERLAP = 0.30          # 函数+常量名重合度下限
DECL_SCAN_LINES = 40


def _strip_leading_text(src: str) -> str:
    """跳过 shebang / encoding / 模块 docstring，返回从 import 开始的部分。"""
    lines = src.splitlines()
    out, in_doc, done = [], False, False
    for ln in lines:
        s = ln.strip()
        if not done and not in_doc:
            if s.startswith("#") or s == "":
                out.append(ln)
                continue
            for q in ('"""', "'''", 'r"""', "r'''"):
                if s.startswith(q):
                    in_doc = True
                    break
            if in_doc:
                if s.count('"""') >= 2 or s.count("'''") >= 2:
                    in_doc = False
                    done = True
                continue
            done = True
        if in_doc:
            if '"""' in s or "'''" in s:
                in_doc = False
                done = True
            continue
        out.append(ln)
    return "\n".join(out)


def names_of(src: str) -> set[str]:
    """提取脚本里定义的函数名与顶层常量名（AST 为准，解析失败退回正则）。"""
    body = _strip_leading_text(src)
    try:
        tree = ast.parse(body)
    except SyntaxError:
        return set(re.findall(r"^\s*def\s+(\w+)", src, re.M)) | \
               set(re.findall(r"^([A-Z_][A-Z0-9_]{2,})\s*=", src, re.M))
    out = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and re.fullmatch(
                        r"[A-Z_][A-Z0-9_]{2,}", t.id):
                    out.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            if re.fullmatch(r"[A-Z_][A-Z0-9_]{2,}", node.target.id):
                out.add(node.target.id)
    return out


def deny(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        },
        "decision": "block",
        "reason": reason,
    }, ensure_ascii=False))
    sys.exit(0)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        sys.exit(0)

    # 不依赖 tool_name：DSH 传给 hook 的 JSON 里该字段可能缺失或命名不同
    # （2026-12-03 实测：原本按 tool_name=="Write" 判断，hook 完全没触发，
    #   对比 memory_size_gate.py 的做法——只看 tool_input 的内容形态，更鲁棒）。
    ti = data.get("tool_input") or {}
    if not isinstance(ti, dict):
        sys.exit(0)
    content = ti.get("content")
    if not isinstance(content, str) or not content:
        sys.exit(0)          # 只有 Write 会带 content；Edit/MultiEdit 不管
    path = str(ti.get("file_path") or ti.get("path") or "")
    if not path:
        sys.exit(0)

    # 只管新建 .py；已存在的是修改，不管
    p = Path(path)
    if p.suffix.lower() != ".py" or p.exists():
        sys.exit(0)

    # 只检查看起来像绘图脚本的
    if not FIGURE_HINT.search(path):
        sys.exit(0)

    head = "\n".join(content.splitlines()[:DECL_SCAN_LINES])
    m = SOURCE_DECL.search(head)
    if not m:
        deny(
            "新建绘图脚本缺少来源声明（2026-12-03 侯彭姣项目翻车后的硬规则）。\n\n"
            "用户说「仿照/参照/照着 X 图」时，必须先找到 X 图的源脚本，"
            "**复制它再改**，而不是读一眼就从头写。\n\n"
            "请在文件头 40 行内加一行：\n"
            "  # SOURCE: <源脚本绝对路径>   ← 仿照现有图（推荐，会校验重合度）\n"
            "  # SOURCE: original           ← 确实全新、无参考图\n\n"
            f"当前文件：{path}"
        )

    src_ref = m.group(1).strip().strip('"\'')
    if src_ref.lower() in ORIGINAL_MARKS:
        sys.exit(0)

    src_path = Path(src_ref)
    if not src_path.exists():
        deny(
            f"SOURCE 指向的文件不存在：{src_ref}\n\n"
            "请填真实存在的源脚本绝对路径；如果这张图确实是全新的、没有参考图，"
            "写 `# SOURCE: original`。"
        )

    try:
        src_text = src_path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        sys.exit(0)

    src_names = names_of(src_text)
    new_names = names_of(content)
    if not src_names or not new_names:
        sys.exit(0)

    shared = src_names & new_names
    overlap = len(shared) / len(src_names)
    if overlap < MIN_OVERLAP:
        deny(
            f"检测到疑似「假改源码、实为重写」。\n\n"
            f"源脚本：{src_ref}\n"
            f"  源脚本定义 {len(src_names)} 个函数/常量：{sorted(src_names)[:8]}…\n"
            f"  新脚本只复用了 {len(shared)} 个（重合度 {overlap:.0%}，"
            f"阈值 {MIN_OVERLAP:.0%}）\n\n"
            "正确做法：把源脚本**整份复制**过来，改路径/数据源/标签，"
            "保留它的版面骨架、引线逻辑、锚点常量。只重写要变的那部分。\n"
            "若确实是无参考的全新图，改声明为 `# SOURCE: original`。"
        )

    sys.exit(0)


if __name__ == "__main__":
    main()