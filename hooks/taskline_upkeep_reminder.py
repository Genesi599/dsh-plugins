# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：让所有 agent 每轮记得维护任务线（群聊进度视图）。

Why（2026-11-11 用户令）：「让所有 agent 记得维护任务线，写成 hook」。
反复出现的两种浪费：
  ① 任务线里灌长文（分点长文、交接摘要全文、根因长篇、逐文件清单、复述用户原话）——
     用户原话「任务线的消息还是太琐碎了，放进度摘要就行」，长文把重要信息淹掉；
  ② 分身做完不交接就停着，或者拿「等用户」「先汇报一下」当收尾。

规则落成每轮提醒；细节归档位置也写清楚，避免 agent 以为「不写长文 = 不写细节」。
"""
import json
import re
import sys

try:  # hook stdin/stdout 强制 UTF-8（Windows python 默认 GBK，喂 UTF-8 会乱码）
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

MSG = (
    "【任务线维护 · 每轮】任务线是**进度视图**，不是报告夹。\n"
    "1) 回报固定 3 段、**≤5 行 / ≤400 字**：①做了什么 ②结果与关键数据（commit / 实测数字 / 产物路径）③下一步或待决策。\n"
    "2) 不许往任务线灌：分点长文、交接摘要全文、根因长篇、逐文件改动清单、复述用户原话。"
    "细节去自己那条黑板 section / clone-handoffs 归档 / commit message / 文件本身。\n"
    "3) **分身收尾只有两种合法状态**：没做完 → 继续做，不许停；做完了 → 先给本体发一条含「交接摘要」的回报"
    "（做了什么 / 关键发现或坑 / 产物路径），随即 taskline_archive 回收。禁止把「等用户」「先汇报一下」当收尾。\n"
    "4) 同一事项更新黑板**原条目**，不追加重复段（先读后写）。\n"
    "5) **任务线本身也要改**（2026-11-12 用户令：写了 hook 却不改线 = 白写）："
    "`.hub/projects/<项目>/board.md` 的 `## 任务线` 段是**唯一真源**——"
    "每轮开工先核对自己的线在里面（没有就补 `### <线名>` + `- 目标: …` + `- 状态: active`；"
    "已有线补字段时带上 `- id: <原 taskId>`，否则 id 会按标题重新生成、routing.json 的归线全断）；"
    "收工把 `- 状态:` 改成 active/done/blocked/archived，结论写 `- 结论: …`。"
    "`tasks.json` 只是 board.md 的**投影**（同步时按看板重建），只改 tasks.json 会被覆盖。"
    "也可以走 `POST /hub/task-status`（Host 先回写看板再投影）。"
)

# 用户明确测试意图时，弱化提醒（避免测试轮次被这条占满上下文）
TEST_RE = re.compile(r"测试|试一下|验证一下|只回复|reply with exactly", re.IGNORECASE)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    prompt = str(data.get('prompt') or '')
    context = MSG
    if TEST_RE.search(prompt):
        context = (
            "【任务线维护 · 测试轮次】本轮是测试性质：仍按 3 段 / ≤5 行回报给管理者，"
            "分身做完照常发交接摘要并归档。"
        )
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
