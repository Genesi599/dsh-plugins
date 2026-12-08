# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 报「当前该做什么 / 今天安排」时必须读**实时视图**，且不准把柔性任务钉成固定档。

Why（2026-11-25 杨航当场纠正两处）：
  ① 我用 `/api/schedule?days=1&start=<今天>` 回答「现在应该做什么」——那是**当天日计划**
     （从 09:00 起排、块长 2h）。而网页/APP 显示的是**不带 start 的实时视图**（从当前时刻重排，
     已过去的格被挤掉、其余按小时铺开）。同一分钟两次请求结果不同：
         start=今天 → 10:00–12:00 食蟹猴
         不带 start → 10:00–11:00 注册安卓账号 / 11:00–12:00 食蟹猴
     我报的与用户屏幕不一致，他问「为啥你说的跟 Stelscala 上显示的不一样」。
  ② 我看到某任务没占格，就提议 `fixed=1` 钉成固定档——那是**柔性任务**（只设 deadline），
     钉固定档会破坏调度器按剩余工时排期的能力。固定档只用于「必须准点到场」的课/门诊。

规则（两条，都是硬规则）：
  A. 回答「现在做什么 / 今天的安排」→ 用 `/api/schedule?days=1`（**不带 start**），
     并以服务器实时返回为准；带 `start=` 的只在回放历史日/做守卫测试时用。

C. ⚠️ 为什么这里用 `days=1`、而工时卡脚本用 `days=60`——不是漏改，是问的问题不同
   · 本 hook 答「现在该做什么」→ 要实时视图（今天/近一两天），窗口越短越贴近屏幕所见；
   · `days=60` 服务于「排期分配」→ 柔性任务靠 deadline+remain 铺到未来，窗口越长分配越准
     （worklog_card_guard.ps1 L66-68 用它，理由是同日历视图参数）；
   · 一致性不是目标，问对问题才是。看到两处参数不同，先看这一条，别顺手统一。
   （2026-12-01 Yat2 裁决：维持 days=1，把理由写进注释——让后人看到「有理由的不一致」，不是漏改）
  B. 提议把任务改成 `fixed=1` 前先看它的 `task_type` / `fixed` / `deadline`：
     柔性任务（flexible，靠 deadline+remain 参与排期）**不钉**；只有课/门诊/预约这类
     「必须准点到场」的才用固定档。
"""
import json
import os
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

MUTE_KEY = 'stelscala_live'

MSG = (
    "【Stelscala 排程读取 · 每轮强制】\n"
    "1) 回答「现在该做什么 / 今天安排」→ 只认实时视图 `/api/schedule?days=1`（**不带 start**），"
    "它与网页/APP 显示一致；带 `start=日期` 是「当天日计划」（从 09:00 起排、块长 2h），"
    "两者对已过去时段的处理不同，不能拿来答「现在」。\n"
    "2) 提议 `fixed=1` 钉固定档前，先看 `task_type` / `fixed` / `deadline`："
    "**柔性任务（flexible，靠 deadline+remain 排期）不钉**；只有课/门诊/预约这类必须准点到场的才用固定档。\n"
    "（2026-11-25 杨航两次纠正：报错视图、把柔性任务提议钉成固定档）\n"
    "3) **本 hook 用 days=1、工时卡脚本用 days=60，不是漏改**："
    "hook 答「现在做什么」要最短窗口；days=60 服务「排期分配」（柔性任务铺到未来）。"
    "**一致性不是目标，问对问题才是**——别顺手统一。"
    "（2026-12-01 Yat2 裁决：维持 days=1，理由写进代码注释）"
)

# 触发词：问到「现在/安排/日程/课/该做」这类才注入，避免每轮都占 token
TRIGGERS = ('现在', '该做', '干什么', '做什么', '安排', '日程', '排程', '课', '教室',
            'schedule', 'stelscala', '待办', '今天')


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
    if not any(k in prompt for k in TRIGGERS):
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