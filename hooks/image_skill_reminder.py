# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: 检测到生图/改图意图时,提醒优先用 openrouter-icu-image skill。

Why: 用户装了 openrouter-icu-image skill(openrouter.icu gpt-image-2 文生图/改图),
要求说"生图/改图"时能想起用它。信号触发型——只在 prompt 含相关关键词时注入,不每轮刷。
"""
import json
import sys

from paths import SKILLS_DIR

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

KEYWORDS = [
    "生图", "改图", "生成图片", "生成图像", "生成一张图", "画一张", "画图",
    "出图", "文生图", "P图", "p图", "AI图", "AI 图", "做张图", "做一张图",
    "图片生成", "图像生成", "编辑图片", "编辑图像", "改一下图", "改张图",
]

MSG = f"""【生图/改图 → openrouter-icu-image skill】检测到你想生成或编辑图片,优先用这个已装 skill:
- 位置 {(SKILLS_DIR / "openrouter-icu-image").as_posix()},脚本 scripts/openrouter_icu_image.py(generate 文生图 / edit 改图,默认 gpt-image-2 / 1024x1024)
- key 别用 codex/.env(已失效 401);从 ~/.codex/key_pool.json 取有效 key 设进环境变量 OPENROUTER_ICU_API_KEY 再跑
- 也可直接用 Skill 工具调 openrouter-icu-image"""


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    prompt = data.get('prompt', '') or ''
    if any(k in prompt for k in KEYWORDS):
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}}, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
