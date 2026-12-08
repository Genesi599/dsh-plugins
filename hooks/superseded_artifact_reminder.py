# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：方法/口径一改，同族的旧产物必须当场删掉，不能与新版并存。

用户令 2026-12-05：「旧图就删了好不好啊，不然每次都搞错，更新了方法旧图相关的所有东西都删掉啊，
不要误导后面的agent工作啊，写成hook」。

起因：筛选的「分泌型」判定从 UniProt 换成 HPA 之后，旧版六格图（688→407→78→46→13→5→3）
在 `report_figs`、`report_sub_bulk`、`ligand_driver/figure/screen_steps_v2` 三处都还留着，
下一轮做 deck 时直接挑中了旧图，数字和候选数全错（3 个候选 vs 2 个候选）。

为什么触发条件是这个组合：只在**改方法/换口径**时才需要这套动作；
单纯"看图"或"改措辞"不该刷屏。

输入：stdin JSON {hook_event_name, prompt, cwd, _agent_source}
输出：additionalContext（仅命中时）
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

METHOD_CHANGE = re.compile(
    r"(?:换用?|改用|改成|更新|重算|重做|替换|升级).{0,12}"
    r"(?:方法|口径|判定|标准|注释|数据库|HPA|UniProt|流程|pipeline|版本|新版)"
    r"|(?:方法|口径|判定|标准|数据库|版本).{0,12}(?:换|改|更新|升级|替换)"
)
SCOPE = re.compile(r"(?:图|fig|figure|结果|产物|报告|deck|PPT|run|一次|这批)", re.IGNORECASE)

MSG = (
    "【方法/口径一改 · 旧产物必须当场删干净 · 用户令 2026-12-05】\n"
    "用户原话：「更新了方法旧图相关的所有东西都删掉啊，不要误导后面的agent工作」。\n\n"
    "**做完新版本后，同一批旧产物必须删掉，不许「新旧并存」**——留着最直接的后果是下一轮\n"
    "（可能是另一个 agent）挑中旧图，数字和结论全错。\n\n"
    "**删除流程（顺序不能反）**：\n"
    "1. **先盘点同族**：按 stem 在整个项目里搜，至少覆盖\n"
    "   源图目录（`*/figure/<stem>/`）、`report/sub_*/report_figs/`、`report/report_figs/`、\n"
    "   以及 deck 的 `figs/`；同名文件在不同目录常常是不同版本，md5 要逐个核。\n"
    "2. **先建回滚包**：拷进 `<模块>/_cleanup_backup_<stamp>/` + `MANIFEST.json`（记路径/md5/大小）。\n"
    "3. **改引用再删文件**：`REPORT.md` 里 `<img src=...>`、deck 的 `images=(...)`、\n"
    "   图注文字里的旧数字，全部先切到新版；引用没改就删文件 = 报告断图。\n"
    "4. **删完复核**：再扫一遍，确认「旧 stem + 无新后缀」的文件数为 0；\n"
    "   保留的只能是当前版（必要时把当前版改名带版本后缀，如 `_hpa`）。\n\n"
    "**顺便核对结论级联**：口径一变，数字链和结论常一起变\n"
    "（本次 688→407→78→46→13→5→3 变成 688→618→407→97→36→20→9→4→2，候选从 3 个变 2 个），\n"
    "标题、副标题、bullets、图注、讲者备注要同步改，不能只换图。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not (METHOD_CHANGE.search(prompt) and SCOPE.search(prompt)):
        return
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": MSG,
                }
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()