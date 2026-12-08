# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 检测到"拆分文献组图为子图"任务时,提醒用 split-multipanel-figure skill,
并在完成后按自我维护协议沉淀经验(2026-08-10 用户要求 skill 根据实践自我维护更新)。

与 memory_update_reminder 分工:本 hook 只盯拆图任务(命中关键词才注入);拆图完成后的
经验沉淀由 skill 自带"自我维护协议"执行,本 hook 只提醒别忘了。
信号触发型——只在 prompt 含拆图关键词时注入,不每轮刷;解析失败 failure-open。
"""
import json
import re
import sys

try:  # hook stdin/stdout 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

SIGNALS = re.compile(
    r'(拆分|拆图|切分|切成|子图|子面板|子panel|组图|分割线|分割|分面板|'
    r'multi[- ]?panel|split.*figure|split.*panel|把.{0,12}(图|figure).{0,8}(拆|分|切))',
    re.IGNORECASE,
)

# 供 build_reasonix_prompt.py 提取折叠进 Reasonix system prompt
MSG = """【拆图任务提醒】本条请求涉及"把文献组图拆成子图/panel"。必须:
1. 使用 `split-multipanel-figure` skill 的完整流程(标签像素检测→内容间隙→分割线→scanline 区域裁剪→逐像素验证),不要临场发挥或只靠视觉模型坐标。
2. 拆分完成后,按该 skill 的"自我维护协议"执行反思(布局类型/视觉模型行为/参数/用户新要求/耗时瓶颈),有新教训就更新 skill 自身 LESSONS 区 + memory/figure_multi_panel_split.md,并 commit/push 到 AI-Agent-Hub main。"""


def main():
    try:
        data = json.load(sys.stdin)
        prompt = ""
        try:
            prompt = data["prompt"] or ""
        except Exception:
            pass
        if not prompt:
            return
        if not SIGNALS.search(prompt):
            return  # 非拆图任务,静默
        out = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": MSG,
            }
        }
        print(json.dumps(out, ensure_ascii=False))
    except Exception:
        # failure-open:解析失败什么都不注入
        return


if __name__ == "__main__":
    main()
