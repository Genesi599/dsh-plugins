# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：画 UMAP / 点图必须先查并用 drawing_yh 模板，禁止手搓。

背景（2026-12-05 杨航令）：
  「你画 umap 图用模板了吗，我们有优化好的模板啊，另外还需要点图，也要用优化好的模板，
    不要自己从头画，写成 hook」
  实测事故：`plot_subtype_umap.py` / `plot_subtype_umap_res2.py` 手写 `ax.scatter` + 自己删刻度，
  没用库里的 `add_embedding_axes` 角落箭头键，也没用 `dotplot.marker_dotplot`。

判据：prompt 提到 umap / embedding / 点图 / dotplot / 气泡图 → 注入模板清单。
"""
from __future__ import annotations

import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

TRIGGER = re.compile(r"(umap|t-sne|tsne|embedding|点图|dot\s*plot|dotplot|气泡图|bubble\s*plot)", re.I)

MSG = """[作图模板闸门 · UMAP / 点图必须走 drawing_yh，禁止手搓]

用户令（2026-12-05）：「画 umap 图用模板了吗，我们有优化好的模板啊，另外还需要点图，也要用优化好的模板，不要自己从头画」。

**UMAP / embedding**
- 坐标轴一律用 `from drawing_yh.embedding import add_embedding_axes`
  → `add_embedding_axes(fig, ("UMAP1", "UMAP2"))`：角落箭头键、无刻度、无多余脊线（默认 8 pt）。
- 需要按类别画域轮廓/填充时用 `from drawing_yh.embedding_domain import draw_gapfilled_embedding_domains`
  （`gapfilled_embedding_outline` / `filter_main_embedding_components` / `trim_points_inside_reference_domain` 配套）。
- 数值叠加面板用 `from drawing_yh.umap_overlay import umap_value_panels / draw_da_umap_panel`。
- **不要**再手写 `ax.set_xticks([]) + ax.spines` 收尾、也不要自己画箭头键。

**点图 / 气泡图**
- `from drawing_yh.dotplot import marker_dotplot`
  → 输入长表 `data`（列：subtype / gene / avg_expr / pct_expr，参数名可改），另有
    `row_order`、`gene_order`、`scale_per_gene`、`size_pcts`、`row_colors`、`legend_loc`。
- 富集类点图用 `drawing_yh.enrichment_dotplot.plot_enrichment_dotplot`；
  单指标散点用 `drawing_yh.dot_chart.plot_dot_chart`。

**硬要求**：脚本必须出现 `import drawing_yh`（或其子模块）与 `save_fig(`；落盘前 `audit_layout(..., raise_on_fail=True)`。
若不满足，先改用模板再画。
"""


def main() -> None:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        sys.stdout.write("{}")
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        sys.stdout.write("{}")
        return
    prompt = str(data.get("prompt") or "")
    if not TRIGGER.search(prompt):
        sys.stdout.write("{}")
        return
    sys.stdout.write(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": MSG,
        }
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()