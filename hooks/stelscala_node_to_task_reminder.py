# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 「提前提醒我准备 X」这类**节点提醒** → 写 Stelscala 任务，不建 DSH 定时任务。

Why（2026-12-08 杨航纠偏）：
  我收到「需要提前提醒我准备文献汇报」，就用 `schedule_create` 建了 3 条 DSH 定时任务
  （schedule-83f76aa7 / 776b6d37 / 803b457c）。用户当场纠正：
  「是写到 stelscala 的任务，不是让你创建 DSH 的定时任务，以后也是，写成 hook」。

  两者不是同一层东西：
    · **Stelscala 任务**（POST /api/tasks）→ 进用户日程视图、参与 deadline+remain 排期、
      占项目预算、出现在 /api/schedule、可被拖动与计时，是「要完成的一件事」。
    · **DSH 定时任务**（schedule_create）→ 到点在某个会话里弹一条消息，
      不进球哥日程、不占预算、不计工作量，只适合「周期性运维动作」。
  用 schedule 承载「准备节点」，提醒完就没了，用户日程里仍空白 —— 等于没安排。

一条判据（照着分，不要凭感觉）：
  · 一次性、有交付物、有截止日、需要占时间去做 → **建 Stelscala 任务**
    （提前提醒 = 任务 deadline 设在那天 + remain_time 估工时，系统自己往前铺）
  · 每天/每周固定时点的运维动作（录音整理、工时卡、盘监控、会议点名）→ 才用 schedule_create

正确动作链（缺一步都算没做完）：
  1) `POST /api/tasks`，body: name / remain_time(小时) / deadline(YYYY-MM-DD) / tags(**数组**) / description
     ⚠️ tags 必须传数组 `["博士毕业","课程"]`；传逗号字符串会被逐字符拆成 ['课','程',...]
  2) `PUT /api/tasks/<urlencode(name)>` body `{"parent": "<顶层项目名>"}`
  3) `GET /api/tasks` 回读核 parent / deadline / tags
  4) `GET /api/schedule?days=N` 核它真排进日程（排不进多为项目周预算满 → 报用户，别自己改预算）
"""
import json
import os
import re
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

MUTE_KEY = 'stelscala_node'

MSG = (
    "【节点提醒 · 写成 Stelscala 任务，不建 DSH 定时任务 · 每轮强制】\n"
    "用户说「提前提醒我准备 X」「在 Y 之前提醒我」这类**节点提醒** → "
    "**一律 `POST /api/tasks` 建 Stelscala 任务**，不要 `schedule_create`：\n"
    "  1) body: `name` / `remain_time`(估算小时) / `deadline`(YYYY-MM-DD) / "
    "`tags`(**数组**，如 `[\"博士毕业\",\"课程\"]`；传逗号字符串会被逐字符拆烂) / "
    "`description`(写交付物 + 验收 + 相关文件绝对路径)；\n"
    "  2) `PUT /api/tasks/<urlencode(name)>` body `{\"parent\":\"<顶层项目名>\"}` 挂项目；\n"
    "  3) `GET /api/tasks` 回读核 parent / deadline / tags；\n"
    "  4) `GET /api/schedule?days=N` 核它**真排进日程**（排不进多半是该项目周预算满 → "
    "报用户决定，别自己改预算）。\n"
    "判据：一次性、有交付物、有截止日 → **任务**；每天/每周固定时点的运维动作"
    "（录音整理/工时卡/盘监控）→ 才用 `schedule_create`。\n"
    "⚠️ 提前提醒不需要额外定时器：deadline + remain_time 会让系统自己往前铺。\n"
    "（2026-12-08 杨航：「是写到 stelscala 的任务，不是让你创建 DSH 的定时任务，以后也是，写成 hook」）"
)

# 触发：既要像「提醒」，又要像「准备/待办」，避免纯询问误触发
REMIND_WORDS = ('提醒', '别忘了', '记得', '提前', '到点', '节点')
PREP_WORDS = ('准备', '写', '做', '交', '汇报', '答辩', '定稿', '排练', '选题', '入组',
              '材料', '复习', '提交', '申请')
# 明确是周期运维，不是节点提醒 —— 交回 schedule
CRON_WORDS = ('每天', '每晚', '每日', '每周', '每小时', '定时任务', 'cron')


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
    if not prompt:
        sys.exit(0)
    if not any(k in prompt for k in REMIND_WORDS):
        sys.exit(0)
    if not any(k in prompt for k in PREP_WORDS):
        sys.exit(0)
    if any(k in prompt for k in CRON_WORDS):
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