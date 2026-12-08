#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""PreToolUse hook：画富集图必须用 drawing_yh 的现成模板，不要手写。

Why（2026-12-04 侯彭姣项目实际翻车）：
  做 GO/KEGG 功能富集图时，我直接手写了 `ax.barh(...)` 横条（只有 term + 计数），
  完全没查 `drawing_yh` 里已有的模板。用户看到后问「功能富集图为啥不用我们优化好的模板」。
  模板 `drawing_yh/bar/enrichment_bar/enrichment_bar.py::_single_enrich` 早已做好：
  条内写 term、条下斜体写**命中基因**、长度编码 -log10(nominal P)、宽度按最长 term 自适应。
  手写版的致命缺陷是**看不到命中了哪些基因**——而富集图的价值恰恰在这里。

  「仿照/复用现成模板」这条规则我在作图 checklist 里读过很多次，但一直靠自觉；
  这次同样的错误在「仿照骨髓定位图」时也犯过（只读一个函数就重写）。所以把它机械化。

机制：
  新建 .py 且像是画富集图（barh/dotplot + 富集语汇，或 -log10(P) 编码）
  却没有导入任何 drawing_yh 富集模板 → deny，并列出该用哪个。

  已有文件（Edit）不检查；非富集脚本不检查。

可用模板（提示里会列出）：
  - drawing_yh.bar.enrichment_bar._single_enrich    单向富集条（含命中基因）
  - drawing_yh.bar.enrichment_bar.enrich_up_down    上调/下调双向
  - drawing_yh.bar.enrichment_bar.enrichment_combo  2×2 四宫格（GO/KEGG × up/down）
  - drawing_yh.heatmap.enrichment_dotplot.plot_enrichment_dotplot  富集气泡图
  - drawing_yh.heatmap.oydeg_enrichment.plot_oydeg_heatmap_enrichment  热图+富集组合
"""
import json
import re
import sys
from pathlib import Path

# 看起来像在画富集图
ENRICH_WORDS = re.compile(
    r"(enrich|富集|GO[_ ]?(BP|MF|CC|biological|molecular|cellular)|KEGG|pathway|term)",
    re.I)
PLOT_SIGNALS = re.compile(
    r"(\.barh\(|barh\(|\.scatter\(|imshow\(|plt\.subplots|add_subplot)")

# 已经用了模板的迹象
TEMPLATE_IMPORT = re.compile(
    r"(enrichment_bar|_single_enrich|enrich_up_down|enrichment_combo|"
    r"plot_enrichment_dotplot|plot_oydeg_heatmap_enrichment|enrichment_dotplot|"
    r"oydeg_enrichment)")

# 明确声明不走模板（比如只是读富集结果做表、或自绘示意）
EXEMPT_MARK = re.compile(
    r"#\s*(NO_ENRICH_TEMPLATE|非富集图|不走富集模板)\s*[:：]", re.I)

TEMPLATES = """\
  · drawing_yh.bar.enrichment_bar._single_enrich(analysis_type, df=..., bar_color=...)
      单向富集条：条内 term + 条下斜体命中基因，长度 = -log10(nominal P)
  · drawing_yh.bar.enrichment_bar.enrich_up_down(analysis_type, up_file, down_file, ...)
      上调/下调双向
  · drawing_yh.bar.enrichment_bar.enrichment_combo(up_genes, down_genes, ...)
      2×2 四宫格（GO/KEGG × up/down）
  · drawing_yh.heatmap.enrichment_dotplot.plot_enrichment_dotplot(...)
      富集气泡图
  · drawing_yh.heatmap.oydeg_enrichment.plot_oydeg_heatmap_enrichment(...)
      热图 + 富集组合"""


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

    # 不依赖 tool_name：DSH 传的 JSON 里该字段可能缺失（2026-12-03 实测）
    ti = data.get("tool_input") or {}
    if not isinstance(ti, dict):
        sys.exit(0)
    content = ti.get("content")
    if not isinstance(content, str) or not content:
        sys.exit(0)                      # 只有 Write 带 content；Edit/MultiEdit 不管
    path = str(ti.get("file_path") or ti.get("path") or "")
    if not path:
        sys.exit(0)

    p = Path(path)
    if p.suffix.lower() != ".py" or p.exists():
        sys.exit(0)                      # 只管新建 .py

    head = content[:12000]
    if EXEMPT_MARK.search(head):
        sys.exit(0)
    if TEMPLATE_IMPORT.search(head):
        sys.exit(0)                      # 已用模板，放行
    if not (ENRICH_WORDS.search(head) and PLOT_SIGNALS.search(head)):
        sys.exit(0)                      # 不像画富集图

    deny(
        "检测到在**手写富集图**，但这张图有现成的优化模板。\n\n"
        "drawing_yh 已有富集图模板（条内 term + 斜体命中基因 + -log10(P) 长度编码），"
        "手写 barh 会丢掉「命中了哪些基因」这一关键信息：\n\n"
        f"{TEMPLATES}\n\n"
        "**正确做法**：先读 `python-drawing-yh/drawing_yh/bar/enrichment_bar/enrichment_bar.py`，"
        "用 `_single_enrich` 等函数，只准备输入 df（需 Term / Genes / P-value 三列）。\n"
        "**不要**自己写 `ax.barh` + `ax.text` 拼富集条——那是把已验证的模板重造一遍。\n\n"
        "如果这张图确实不是富集条（例如只是把富集结果排版成表、或自绘示意图），"
        "在文件头加一行 `# NO_ENRICH_TEMPLATE: <原因>` 后重试。\n"
        "另外：图内 term 需先按组织/方向合理性审查，并对近义条目做 Jaccard 去重"
        "（规则见 drawing_standards_heatmap_enrichment.md）。\n\n"
        f"当前文件：{path}"
    )


if __name__ == "__main__":
    main()