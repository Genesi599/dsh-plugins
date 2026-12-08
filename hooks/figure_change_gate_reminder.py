# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 改图必须先等用户确认，再进入下一步。

用户令（2026-10-26）: "改图要等我确认之后再下一步" —— 之前 agent 在改完图后
自动接着重建组图 / 报告 / commit，用户没机会看一眼就先看了成品。

本 hook 在每次用户提问时注入门禁规则：
  * 改图请求（颜色/图例/标签/坐标/面板/排版/重画...）→ 注入「改完只发预览并停下等确认」
  * 用户明确确认（可以/满意/就这样/继续/下一步...）→ 注入「已获确认，放行下一步」
  * 其它请求 → 不注入

只做提示注入，不读凭据、不改文件、不动工具权限。
"""
from __future__ import annotations

import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# 改图动作（用户要求动手改图，而不是问「图里有什么」）
FIGURE_EDIT = re.compile(
    r"(?:改图|重画|重新画|再画|画一版|换个画法|改成|换成|调整|挪|移动|居中对齐|"
    r"颜色|配色|色板|图例|legend|标签|字号|字体|刻度|坐标轴|纵轴|横轴|面板|子图|panel|"
    r"排版|布局|版面|间距|对齐|留白|裁切|遮挡|填充|边框|描边|顺序|排序|"
    r"加个|去掉|删掉|别画|不要画)",
    re.IGNORECASE,
)
FIGURE_CONTEXT = re.compile(
    r"(?:图|plot|figure|panel|子图|组图|热图|散点|柱|箱线|曲线|热力|clock|readout)",
    re.IGNORECASE,
)
# 用户确认词（明显放行）
APPROVAL = re.compile(
    r"(?:可以了|可以|满意|就这样|就这个|没问题|通过|定稿|确认|同意|好|行|OK|ok|继续|下一步|"
    r"推吧|更新吧|提交吧|发上去)",
)
# 本轮已经自带授权（同一句里既改图又说「改完直接更新」）
INLINE_AUTHORITY = re.compile(
    r"(?:改完(?:直接|就|后直接)|不用等|直接(?:更新|重建|推|提交|发布)|一并(?:更新|重建|推到))",
    re.IGNORECASE,
)

GATE = """【改图-确认门禁 · 用户令 2026-10-26 + 2026-11-05 补充（硬规则）】
用户明确要求：**改图必须等他确认之后再进入下一步**。之前 agent 改完图直接重建组图/报告，用户没机会先看，被叫停。
2026-11-05 用户补充：「你每次问我能不能带上图呀」→ **凡是问用户「这样对吗/能不能定稿」，必须把预览图直接内嵌在消息里**，不能只给路径。

本轮执行方式（逐条照做）：
1. **一次只做一件事**：这一轮只改用户点名的那个地方 → 重渲染 → 把预览图**内嵌**在消息正文里 + 一句话说明改了什么/实测数值。
   - 内嵌写法：`![简短说明](D:/绝对/路径/预览.png)`（**正斜杠**；工作区内可用相对路径 `![说明](figs/x.png)`）。
   - **禁止**只给路径文字、禁止 `MEDIA:`/`#media:` 前缀、禁止反斜杠路径（会被当成 URL scheme 显示 "Image preview unavailable"）。
   - 若确实无法内嵌（纯文本模型/图片不可用），要明说原因，而不是默默只发路径。
2. 发完预览**立即停下**，明确问一句「这样对吗 / 要不要继续」——**这一问必须和上一条内嵌图同处一条消息**，不许先问后补图。
3. **用户未确认前，禁止**：重建组图（`build_layout.py`）、跑报告三连（`collect_report_figs.py` / `_distribute_figs_to_subs.py` / `build_combined_report.py`）、改图注或报告正文、`commit`、`push`、以及任何「顺手把这版推到正式图里」的动作。
4. 只有用户**显式确认**（"可以/满意/就这样/继续/下一步/推吧"）之后，才可进入下一步；用户只说了新的修改点，仍算未确认。
5. 例外：用户在**同一条消息**里明确要求「改完直接更新/重建/提交」（本轮已含此类授权），才可在改完后继续下一步，并在汇报里注明"按本轮授权已更新"。
6. 不要把「audit 通过」当成用户验收：机械 audit 只证明版面合规，不代表用户满意。
"""

APPROVED = """【改图门禁 · 已获用户确认】
上一版改动用户已确认，本轮可以进入下一步（重建组图 / 报告三连 / 图注同步 / commit 等）。
仍按老规矩：先汇报做了什么，再执行后续动作；组图相关改动记得同步 `layout_*.yaml` 图注、`REPORT.md` 与 `collect_report_figs.py` 清单。
"""


def should_gate(prompt: str) -> bool:
    if not prompt.strip():
        return False
    if INLINE_AUTHORITY.search(prompt):
        return False
    if not FIGURE_EDIT.search(prompt):
        return False
    # 「图里有什么 / 为什么」这类解读问题不触发；必须有改图动词
    return True


def is_approval(prompt: str) -> bool:
    return bool(APPROVAL.search(prompt)) and not FIGURE_EDIT.search(prompt)


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0
    prompt = str(payload.get("prompt") or "")
    text = ""
    if should_gate(prompt):
        text = GATE
    elif is_approval(prompt):
        text = APPROVED
    else:
        return 0
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": text,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
