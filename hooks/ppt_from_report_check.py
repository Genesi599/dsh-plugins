# -*- coding: utf-8 -*-
"""PPT 必须由汇报草稿生成（统一走 drawing_yh.report.ppt_engine）。

触发：Bash/PowerShell 里出现 python 运行 *ppt*.py，或 Write/Edit 写 *ppt*.py 类脚本。
判据（任一不满足 → remind / block）：
  1. 脚本必须 import drawing_yh.report.ppt_engine（禁止自己用 python-pptx 从零搭页）
  2. 脚本必须有 load_draft_specs / build_draft_ppt 调用（草稿驱动，而不是手写页面内容）
  3. 数据源应为项目 REPORT.md 或 DRAFT.md 的 ## 汇报草稿 · 节
允许的例外：仅做导出/审计的脚本（export_*.py / audit_*.py）不拦。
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

PPT_CMD = re.compile(r"(ppt|pptx)", re.I)
BUILD_HINT = re.compile(r"(build|make|gen).*ppt|ppt.*(build|make|gen)|build_ppt", re.I)
EXEMPT = re.compile(r"(export|audit|check|verify|render)", re.I)

MSG = """[PPT 生成流程强制] 本项目及以后所有 PPT 必须由汇报草稿生成，不得用 python-pptx 从零搭页。

正确流程（与 B 细胞项目一致）：
1. 在 `<sub_report>/REPORT.md` 或 `ppt_flow/DRAFT.md` 写 `## 汇报草稿 · xxx` 节，每节一页，必含：
   `**PPT 页标题**` / `**PPT 副标题**` / `**主信息**` / `**主图**`(img 引用报告图库) / `**右侧 3 bullets**` / `**讲者备注**`
2. 项目侧只写两个薄壳：`ppt_draft.py`（校验）+ `build_ppt_draft.py`（构建），内部调
   `drawing_yh.report.ppt_engine.{load_draft_specs,validate_draft_specs,build_draft_ppt}`
3. 图只画一次（报告图库），PPT 只引用；数字从报告节取，不另算

例外：仅做导出/渲染/审计的脚本（export_/audit_/render_ 前缀）不受此限。
参考实现：`D:\\Projects\\HouPengjiao\\report\\ppt_flow\\{_draft_config.py,ppt_draft.py,build_ppt_draft.py}`"""


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}
    cmd = " ".join(
        str(payload.get(k, "") or "")
        for k in ("tool_input", "command", "prompt", "content", "new_string")
    )
    if not cmd:
        return 0
    if not PPT_CMD.search(cmd):
        return 0
    if EXEMPT.search(cmd):
        return 0
    uses_engine = "ppt_engine" in cmd
    has_draft_api = ("load_draft_specs" in cmd) or ("build_draft_ppt" in cmd)
    if uses_engine and has_draft_api:
        return 0
    if BUILD_HINT.search(cmd) or "python-pptx" in cmd or "Presentation(" in cmd:
        print(json.dumps({"context": MSG}, ensure_ascii=False))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
