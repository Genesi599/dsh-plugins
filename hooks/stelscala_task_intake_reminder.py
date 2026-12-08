# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 用户直派的新交付 → **先写进 Stelscala 并挂到对应项目**，再谈执行。

Why（2026-12-04 杨航当场两次追问）：
  ① 「为啥不添加任务到 stelscala」——用户口头派了「今晚前把 B 细胞比例图优化好 + Il16 整理成 PPT 发耿佳琪」，
     我直接去查数据、谈执行，**没有往 Stelscala 建任务**。我的职责是日程管家，第一动作应是入库。
  ② 「你不放到对应的项目下面吗？」——建了任务但没设 `parent`，成了顶层孤立任务；
     挂上项目后还暴露了第三个坑：**该项目周预算已满 → 排不进去**，而我没主动核。

三条硬规则（对应上面三个坑）：
  A. 用户直派的新交付（带 deadline 或明确交付物）→ **第一步 `POST /api/tasks`** 建任务，
     带 `remain_time`（估算小时）/ `deadline` / `tags` / `description`；
     **不要**先回话、先开任务线、先动手分析。
  B. **必须挂到对应项目**：`PUT /api/tasks/<name>` 传 `parent=<项目父任务>`
     （父任务 = `/api/tasks` 里没有 parent 的顶层项目名，如
      `B细胞清除延缓衰老` / `侯彭姣` / `胸腺衰老课题` / `视网膜衰老…`）。
  C. 入库后**核一遍真进日程没有**：读 `/api/schedule?days=1`（**不带 start**）。
     没排进去最常见的原因是该项目周预算已满——用 `/api/project_budgets` 的 `weekly_hours`
     对 `/api/history?days=7` 的本周已记小时数，**当场报给用户**让他决定（改预算 / 改期限 / 手动拖），
     不要自己闷头改预算。

佐证（都是真实发生的）：
  · 2026-12-04 未入库 → 被问「为啥不添加任务到 stelscala」；
  · 同日建了但无 parent → 被问「你不放到对应的项目下面吗？」；
  · 挂上 parent 后 B 细胞那条**排不进今天**（周预算 5.0h，本周已记 5.00h），
    而侯彭姣无预算项目反而占了两格——若不核对预算，就会给出「已排期」的错误结论。

⚠️ 「任务线」是 agent 的进度视图（board.md / tasks.json），**不是用户的日程**；
   两者不能互相替代：交付进 Stelscala 才算进了用户日程。
"""
import json
import os
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

MUTE_KEY = 'stelscala_intake'

MSG = (
    "【直派任务 · 先入库再动手 · 每轮强制】\n"
    "用户直接给的新交付（带 deadline / 明确交付物）→ **第一步写进 Stelscala**，"
    "不要先回话、先开线、先分析：\n"
    "  1) `POST https://123.56.89.124/api/tasks`，body 含 `name` / `remain_time`(估算小时) / "
    "`deadline`(YYYY-MM-DD) / `tags` / `description`（description 写全数据路径与限制，防后人重做）；\n"
    "  2) **必须挂到对应项目**：`PUT /api/tasks/<name>` 传 `parent=<顶层项目名>`"
    "（如 `B细胞清除延缓衰老` / `侯彭姣` / `胸腺衰老课题`）；建完立即 `GET /api/tasks` 回读核 `parent`；\n"
    "  3) **核它真排进日程没有**：读 `/api/schedule?days=1`（**不带 start**）。"
    "排不进去最常见是该项目周预算已满——用 `/api/project_budgets` 的 `weekly_hours` 对 "
    "`/api/history?days=7` 的本周已记小时，**报给用户让他决定**（改预算/改期限/手动拖），不要自己改预算。\n"
    "⚠️ 「任务线」（board.md / tasks.json）是 agent 进度视图，**不是用户日程**；交付进 Stelscala 才算进日程。\n"
    "（2026-12-04 杨航两次追问：「为啥不添加任务到 stelscala」「你不放到对应的项目下面吗？」）"
)

# 触发：既要像「新交付（带期限）」，又要像「要我做事」，避免闲聊误触发
DEADLINE_WORDS = ('之前', '今晚', '明天', '后天', '周末', '本周', '这周', '今天', 'deadline',
                  '尽快', '前完', '前给', '前发')
ACTION_WORDS = ('做', '分析', '整理', '写', '交付', '发给', '发我', '优化', '出图', '做成',
                '画', '改', '准备', '汇总')


def _muted() -> bool:
    raw = os.environ.get('DSH_HOOK_MUTE', '')
    if not raw:
        return False
    items = [x.strip().lower() for x in raw.split(',') if x.strip()]
    return 'all' in items or MUTE_KEY in items


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    if _muted():
        sys.exit(0)

    prompt = str(data.get('prompt') or '')
    if not any(k in prompt for k in DEADLINE_WORDS):
        sys.exit(0)
    if not any(k in prompt for k in ACTION_WORDS):
        sys.exit(0)
    # 询问「现在做什么 / 今天安排」这类反问不算新交付
    if any(k in prompt for k in ('现在该做', '现在做什么', '今天安排', '日程安排是什么', '排程是什么')):
        sys.exit(0)

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": MSG,
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()