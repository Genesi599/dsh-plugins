# -*- coding: utf-8 -*-
"""作图必须走 yh-drawing 模板；新图型先查重、再注册模板。

硬判据：
  1. 作图脚本必须 `import drawing_yh`（模板库入口，自带 Arial / 8pt / 脊线规范）
  2. 落盘必须 `save_fig()`（内置 overlap / outside / 8pt / marker 门禁）
  3. 只用原生 matplotlib 拼的图 -> 提示改用模板
  4. 向 python-drawing-yh 新增模板文件 -> 必须先查重（库里是否已有同类图），
     带查重命令才放行；有同类就改现有模板，不新建
例外：探索性诊断图（%TEMP% / _dbg / _preview / _scratch）与导出/审计脚本不拦。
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

PLOT_HINT = re.compile(r"(matplotlib|pyplot|\bplt\.|save_fig\(|plt\.subplots)", re.I)
EXEMPT = re.compile(r"(%TEMP%|\$TEMP|/tmp/|_dbg|_preview|_scratch|export_|audit_|check_|verify_)", re.I)
SEARCH_HINT = re.compile(r"(rg\s+-n|grep\s+-r|Select-String|TEMPLATE_SEARCH)", re.I)

# 规则 5：手写图元拼出来的新图型
NEW_CHART_HINT = re.compile(r"(save_fig\(|plt\.subplots\(|fig,\s*ax\s*=)", re.I)
MANUAL_PRIMS = (
    r"add_patch\(",
    r"Rectangle\(",
    r"Ellipse\(",
    r"arrowprops=",
    r"ax\.annotate\(",
    r"ax\.scatter\(",
    r"ax\.text\(",
    r"ax\.plot\(",
    r"ax\.fill_between\(",
    r"imshow\(",
)

MSG_NEW_CHART = """[新图型必须先注册模板] 这次作图包含手写图元：{prims}

按用户令（2026-11-05）：**项目脚本里用手写图元拼出来的新图型，必须先在 python-drawing-yh 注册模板，再在项目里调用**，不能只在项目脚本里一次性手搓。

注册前先查重（缺一不可，附带命中数）：
  1) rg -n "<关键词>" C:/Users/yh109/Documents/GitHub/python-drawing-yh/drawing_yh
  2) rg -n "<关键词>" C:/Users/yh109/Documents/GitHub/python-drawing-yh/example_gallery
  3) 读 drawing_yh/__init__.py 模块清单确认无功能重叠
  -> 有同类：改现有模板（加参数/开关），不要新建
  -> 确无同类：才注册，并附「查重结论：无同类，命令=<...> 命中数=0」

注册四步：
  a. 在 drawing_yh/<chart_type>/ 新增函数（签名与既有模板一致，返回 fig/ax）
  b. 该包 __init__.py 与顶层 drawing_yh/__init__.py 导出（含 __all__）
  c. example_gallery/build_gallery.py 加 generate_* 函数 + Example(...) 目录条目
  d. python example_gallery/build_gallery.py 重建（示例数 +1，manifest 出现新 slug）
最后项目脚本改为调用该模板，只留数据准备与参数。

参考实例（2026-11-05 实战）：PCA 2xIQR 离群筛查 → drawing_yh.pca.pca_iqr_outlier_screen
（此前手写 Rectangle + 黑叉 + annotate，被用户发现"模板库里没有这张图"，已补注册）"""


MODULES = (
    "volcano_plot", "pca", "heatmap", "bar", "box_plot", "violin_plot", "bubble",
    "venn", "chord", "network", "scatter", "dot_plot", "pie_chart", "dumbbell",
    "lollipop", "dose_response", "michaelis_menten", "hybrid_chart", "icon",
    "cell_schematic", "assembly", "report",
)

MSG_TEMPLATE = """[作图模板强制 · yh-drawing] 所有科研图必须用 drawing_yh 模板库出图。

要求：
1. `import drawing_yh`（自带 rcParams：Arial / 8pt / 脊线只留左下）
2. 调用现成模板模块，例如：
   - 火山图 `drawing_yh.volcano_plot.volcano(df, x, y, ...)`
   - PCA `drawing_yh.pca`（质心参考线 `parallel_centroid_guides`）
   - 热图 `drawing_yh.heatmap` / 箱线 `drawing_yh.box_plot` / 小提琴 `drawing_yh.violin_plot`
   - 条形 `drawing_yh.bar` / 气泡 `drawing_yh.bubble` / Venn `drawing_yh.venn`
   - 弦图 `drawing_yh.chord` / 网络 `drawing_yh.network` / 组图 `drawing_yh.assembly`
3. 落盘只准 `drawing_yh.save_fig(fig, ...)`（内置 overlap/outside/8pt/marker 门禁）

没有合适模板时（新图型），先查重、再注册，最后才画：
   0. 查重（缺一不可，把命令与命中数写进说明）：
      rg -n "<关键词>" C:/Users/yh109/Documents/GitHub/python-drawing-yh/drawing_yh
      rg -n "<关键词>" C:/Users/yh109/Documents/GitHub/python-drawing-yh/example_gallery
      再读 drawing_yh/__init__.py 的模块清单，确认无功能重叠
      -> 有同类：改现有模板（加参数/开关），不新建
      -> 确无同类：才走下面四步，并附「查重结论：无同类，命令=<...> 命中数=0」
   a. 在 drawing_yh/<chart_type>/ 新建模块，签名与现有模板一致（返回 fig/ax、过 save_fig 门禁）
   b. 在该目录 __init__.py 与顶层导出登记
   c. example_gallery 加示例页 -> python example_gallery/build_gallery.py 重建
   d. 项目侧再 import 新模板出图

例外：探索性诊断图（%TEMP% / _dbg / _preview）与纯导出/审计脚本不拦。"""

MSG_SEARCH = """[模板注册查重] 在 python-drawing-yh 新增或修改模板前，必须先查重确认库里没有同类图：
  1) rg -n "<关键词>" C:/Users/yh109/Documents/GitHub/python-drawing-yh/drawing_yh
  2) rg -n "<关键词>" C:/Users/yh109/Documents/GitHub/python-drawing-yh/example_gallery
  3) 读 drawing_yh/__init__.py 模块清单，确认功能无重叠
有同类 -> 改现有模板（加参数/开关），不要新建；
确无同类 -> 才新建，并在说明里写「查重结论：无同类，命令与命中数」。
（在命令里附上检索命令即可放行。）"""


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}
    text = " ".join(str(payload.get(k, "") or "") for k in
                    ("command", "tool_input", "content", "new_string", "prompt"))
    if not text:
        return 0
    if EXEMPT.search(text):
        return 0

    is_plot = bool(PLOT_HINT.search(text)) or ("drawing_yh" in text)
    if not is_plot:
        return 0

    has_lib = "drawing_yh" in text
    has_gate = "save_fig" in text
    uses_module = any(m in text for m in MODULES)

    # 规则 4：注册新模板的写操作必须带查重证据
    touches_lib_repo = "python-drawing-yh" in text
    writes_template = bool(re.search(r"(New-Item|Set-Content|Add-Content|mkdir|touch )", text, re.I))
    if touches_lib_repo and writes_template and not SEARCH_HINT.search(text):
        print(json.dumps({"context": MSG_SEARCH}, ensure_ascii=False))
        return 0

    # 写模板库本身（已带查重）不要求 save_fig：模板文件不负责落盘
    if touches_lib_repo and SEARCH_HINT.search(text):
        return 0

    # 规则 5：项目脚本里手写图元拼新图型 → 必须先注册模板，再在项目里调用
    if not touches_lib_repo and NEW_CHART_HINT.search(text):
        manual = [p for p in MANUAL_PRIMS if re.search(p, text)]
        if len(manual) >= 2:
            print(json.dumps({"context": MSG_NEW_CHART.format(prims=", ".join(manual))},
                             ensure_ascii=False))
            return 0

    if has_lib and has_gate:
        return 0
    if has_lib and uses_module:
        print(json.dumps({"context": "[作图闸门] 用了 drawing_yh 模板但未见 save_fig()，落盘必须走 save_fig(audit=True)。"}, ensure_ascii=False))
        return 0
    print(json.dumps({"context": MSG_TEMPLATE}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
