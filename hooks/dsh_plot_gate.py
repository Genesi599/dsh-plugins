# -*- coding: utf-8 -*-
"""DSH 侧的「作图前置闸门」——Claude Code 的 hook 在 DSH 会话里不触发，用本脚本补位。

背景：`hooks/drawing_standards_check.py` 已存在并注册在 `~/.claude/settings.json` 的
PreToolUse，但那只对 Claude Code 生效。DSH（DeepSeek Harness）不读该 settings，
所以作图意图没有任何拦截 → 2026-11-04 出现「手写 matplotlib 出图、事后才补门禁」。

用法（任何 harness 都可用）：
  1) 出图前自检：python hooks/dsh_plot_gate.py --check
     打印 drawing_standards_checklist.md 的核心条目 + 图型模块映射
  2) 跑作图脚本：python hooks/dsh_plot_gate.py path/to/make_fig.py [...args]
     脚本若未 import drawing_yh 的 save_fig（或未显式 audit），直接拒绝运行并返回 2
  3) 只做静态检查：python hooks/dsh_plot_gate.py --audit path/to/make_fig.py

判据（硬）：
  - 必须出现 `save_fig(` 或 `audit_layout(` 之一
  - 必须出现 `drawing_yh` 的 import
  - 不允许出现 `plt.savefig(` 直接落盘（绕过门禁）
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys
_DSH_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 2026-11-12: 子进程不弹控制台窗口

MEM_DIR = pathlib.Path(r"C:\Users\yh109\Documents\GitHub\AI-Agent-Hub\memory")
CHECKLIST = MEM_DIR / "drawing_standards_checklist.md"
STYLE = MEM_DIR / "preferences_drawing_style.md"

MODULE_MAP = {
    "PCA / OPLS-DA": "drawing_yh/pca/（PCA.py / PLS-DA.py，注意默认会标注每个样本，需关标签）",
    "火山图": "drawing_yh/volcano_plot/volcano（自带 adjustText 自动避让，label_n 控制标注数）",
    "热图": "drawing_yh/heatmap/",
    "箱线/小提琴": "drawing_yh/box_plot/ · violin_plot/",
    "富集条形": "drawing_yh/bar/（enrichment_bar 风格：barh + 条内 term）",
    "气泡": "drawing_yh/bubble/",
    "Venn": "drawing_yh/venn/",
    "网络/弦图": "drawing_yh/network/ · chord/",
    "组图拼版": "drawing_yh/assembly/build_layout（项目侧 figure_assembly）",
}

RULE_HINT = """【作图前置闸门 · DSH 版】
1. 先读 checklist：{checklist}
2. 先读样式标准：{style}
3. 图型必须优先用模板库：{modules}
4. 尺寸用 compute_figsize / autoshrink_figsize 反算，不要手挑 figsize
5. 落盘只准 save_fig(audit=True)；禁止 plt.savefig 直出
6. 出图后按 drawing_text_position_audit.md 做 bbox 审计（审计前 canvas.draw()）
"""


def show_rules() -> None:
    print(RULE_HINT.format(checklist=CHECKLIST, style=STYLE,
                           modules="\n   - ".join([""] + [f"{k} -> {v}" for k, v in MODULE_MAP.items()])))
    if CHECKLIST.exists():
        print(f"\n[checklist 首 20 行 · {CHECKLIST.name}]")
        for i, line in enumerate(CHECKLIST.read_text(encoding="utf-8", errors="replace").splitlines()[:20], 1):
            print(f"  {i:>2}| {line}")


def audit(path: pathlib.Path) -> int:
    if not path.exists():
        print(f"BLOCK: 脚本不存在 {path}")
        return 2
    src = path.read_text(encoding="utf-8", errors="replace")
    has_import = bool(re.search(r"(from|import)\s+drawing_yh", src))
    has_gate = bool(re.search(r"\b(save_fig|audit_layout)\s*\(", src))
    raw_save = bool(re.search(r"\bplt\.savefig\s*\(", src)) or bool(re.search(r"\bfig\.savefig\s*\(", src))
    problems = []
    if not has_import:
        problems.append("未 import drawing_yh（应使用模板库而非纯手写 matplotlib）")
    if not has_gate:
        problems.append("未调用 save_fig()/audit_layout()（无版式门禁）")
    if raw_save and not has_gate:
        problems.append("直接调用 savefig 落盘且无门禁（应改为 save_fig(audit=True)）")
    if problems:
        print("BLOCK: 作图脚本不合规 -> " + path.name)
        for p in problems:
            print("   - " + p)
        print()
        show_rules()
        return 2
    print(f"PASS: {path.name}（import drawing_yh + 门禁调用齐全）")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if not args or args[0] == "--check":
        show_rules()
        return 0
    if args[0] == "--audit":
        if len(args) < 2:
            print("用法: --audit <script.py>")
            return 2
        return audit(pathlib.Path(args[1]))
    script = pathlib.Path(args[0])
    rc = audit(script)
    if rc != 0:
        return rc
    print(f"--- 通过闸门，开始运行 {script.name} ---")
    return subprocess.call([sys.executable, str(script)] + args[1:], creationflags=_DSH_NO_WINDOW)


if __name__ == "__main__":
    raise SystemExit(main())
