# -*- coding: utf-8 -*-
"""SessionStart hook: 每次对话开始,强制注入"检查记忆 + 标准 + 留意更新"自检。

Why: CLAUDE.md Duty 1/2 是软指令(模型可能不严格 follow);hook 是 harness 强制注入,
每个新会话都看到,把"读 memory + 遵守标准 + 主动更新"从"靠记性"变成"系统提醒"。

注入走 hookSpecificOutput.additionalContext(同 PreToolUse/UserPromptSubmit hook)。
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from paths import HOME, MEMORY_DIR

try:  # hook stdin/stdout 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

MSG = f"""【开工自检 · 每会话强制(SessionStart hook)】

1. **读记忆**:`{MEMORY_DIR.as_posix()}/MEMORY.md` 索引 + 核心记忆(user_profile / workspace / preferences / environment / knowledge_base);按当前任务读专题(作图→drawing_standards_checklist;报告→preferences_report_html;项目→对应 projects-yh master index)。

2. **遵守已有标准**:绘图规范(drawing-yh + checklist)/ 报告规范(combined 三级 + PPTX 主英副中)/ 沟通极简 / git 逐文件 add 不 -A / 派活降级链 + quota_guard。

2b. **已知坑速查(撞到先查 memory,别现场试错)**:pwsh 退出码 0xC0000142(沙箱下必挂)→ 按 `memory/environment_dsh_executor_crash.md` 处置;控制台 GBK 乱码 → python 加 `-X utf8` / 设 `PYTHONIOENCODING=utf-8`;PowerShell 字符串内别用内插 `$(...)` 套表达式(ParserError);黑盒/长任务先探 1 个样本、失败即止损,别连试 3 轮(skill agent-debug-workflow 2c/2d)——**含对接/比对外部 API 或数据结构:先 GET 一条完整样本对齐字段结构再写码/比对**(2026-11-08 前六次实证:403/400/401 各踩一轮、aliases 嵌套误判、D 批首跑全误报);**命令行别拼复杂 sed/awk(转义易挂),改 scp 传 .sh 再执行;复杂断言/测试落 .py,别内联 -c**;**安全红线:线上系统验证只读,写验证走本地隔离;覆盖式接口(POST 全量覆盖类)先 GET 备份再动**(2026-11-01 星阶双源 POST budgets 抹掉 8 项预算事故);**写 memory/黑板前先量体积(chars + UTF-8 bytes,索引类按 bytes ≤22,000 判),别写完再 trim**;读库/缓存判断"当前状态"前先确认快照新鲜度(SQLite `immutable=1` 读旧快照会误报);校验脚本输出「命中数+遍历数」、比对前先打印 2–3 行样值;**工具输出被截断(如 grep --limit)时不得据此断言「不存在」——先放宽/换关键词复检再下结论**(2026-11-17 双源:例句 Ch.5 差点漏判);**索引行写所属分册 `index_*.md`、不写根 `MEMORY.md`(根文件只登记分册;索引文件按 bytes ≤22,000 判,曾因 22,355B 连一行都加不进去)**;**核对 claim 的真值只能来自原始产物(原始 p 值表/源数据/上游脚本),「与上一版一致」「文档链自洽」不算正确性证据**(2026-11-11 「与上一版一致」致 32 条假 BH 漏检);**多 agent 共用文件时报/判必附 mtime+size,说法冲突先比时间戳**;**拍板类挂 >3 天就按默认方案执行并在产物标「假设X未确认,可按Y推翻」,别提第三轮**。****调试 Chrome(9223)要拉起就用 `scripts/chrome-debug-launch.ps1`(cmd /c start 脱离进程树+幂等+冷却+开 samp 登录页)——别再写"探活死了就拉 about:blank"的自动拉起(2026-11-13 十分钟 6 次重启=6 个空白页,插件 chrome-debug-keeper 已停用)**;**Windows 下打 tar 包用全路径 `C:/Windows/System32/tar.exe`——git-bash/MSYS 的同名 tar 会抢 PATH(后台任务 7 包全废;MSYS 把 `D:` 当主机名)(2026-11-15 双源)**。

3. **主动更新记忆(不等"记一下")**:本会话若出现——
   - 用户新规则 / 纠正 / 确认 → `preferences.md`(带 Why)
   - 新路径 / repo / 项目 → `workspace.md`
   - 新工具 / API / 模型 → `environment.md`
   - 新项目约定 / 数据事实 → 对应专题 memory + master index
   立即写,写后同步 MEMORY.md 索引;**任何 memory 文件 ≤ 22000 chars**,超了拆专题。"""

STATUS_PATH = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "AI-Agent-Hub" / "sync-status.json"


def get_sync_note() -> str:
    if not STATUS_PATH.exists():
        return "\n\n4. **同步状态**:未找到 AI-Agent-Hub 自动同步状态;先运行 `scripts/install_sync_task.ps1 -Apply -RunNow`。"
    try:
        state = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
        timestamp = datetime.fromisoformat(str(state.get("timestamp", "")))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        age_minutes = (datetime.now(timezone.utc) - timestamp.astimezone(timezone.utc)).total_seconds() / 60
        status = str(state.get("status", "unknown"))
        if status == "ok" and age_minutes <= 30:
            return ""
        message = str(state.get("message", "No details"))
        return (
            "\n\n4. **同步状态异常**:"
            f"status=`{status}`,age={age_minutes:.0f} min。{message} "
            f"检查 `{STATUS_PATH.as_posix()}` 和同目录 `sync.log`;不要在未同步时假定另一台电脑已拿到最新记忆。"
        )
    except Exception as exc:
        return f"\n\n4. **同步状态异常**:无法读取 `{STATUS_PATH.as_posix()}`: {exc}"


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        data = {}
    if data.get('hook_event_name') not in ('SessionStart', ''):
        sys.exit(0)
    out = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": MSG + get_sync_note(),
        }
    }
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
