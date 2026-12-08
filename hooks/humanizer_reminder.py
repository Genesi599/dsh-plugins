# -*- coding: utf-8 -*-
"""PreToolUse / UserPromptSubmit hook: 检测"产出报告/文档/PPT 中文内容" → 注入提醒调 humanizer-zh skill 去 AI 味。

限制:hook 不能直接调 skill(hook 是 shell 命令,不能触发工具调用);只能注入强提醒,
Claude 看到后自己调 humanizer-zh。这是最接近"自动调用"的实现。

触发(任一):
  - UserPromptSubmit:prompt 含"做报告/写文档/做PPT/写总结/汇报/讲稿"等产出意图
  - PreToolUse Edit/Write/MultiEdit:file_path 是报告/文档/讲稿类 + content 含较多中文叙述
精准避开:代码 / 数据 / 表格 / config(中文少或非叙述路径)不触发。防抖 5 分钟。
"""
import json
import re
import sys

try:  # hook stdin/stdout 强制 UTF-8(Windows GBK→UTF-8)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

import os
from pathlib import Path

LOCK = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp') / '_humanizer_hook_lock.txt'
DEBOUNCE_SEC = 300

# 用户产出意图(prompt)
INTENT = re.compile(r'((做|写|生成|帮.{0,2}做|帮.{0,2}写|帮.{0,2}生成).{0,12}(报告|文档|总结|综述|讲稿|邮件|汇报|材料|稿件|草稿|ppt|PPT|幻灯|slide|PPTX|pptx|deck)|汇报材料|润色|改.{0,8}邮件)')
# 报告/文档/讲稿文件路径
DOC_PATH = re.compile(r'(REPORT\.md|REPORT_cross|[/\\]report[/\\]|sub_reports|讲稿|_notes\.md|notes\.md|[Mm]anuscript|\.docx|汇报)', re.I)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    event = data.get('hook_event_name', '')

    hit = False
    if event == 'UserPromptSubmit':
        if INTENT.search(data.get('prompt', '')):
            hit = True
    elif event == 'PreToolUse':
        ti = data.get('tool_input', {}) or {}
        fp = str(ti.get('file_path', ''))
        content = str(ti.get('content', '') or ti.get('new_string', ''))
        zh = len(re.findall(r'[一-鿿]', content))  # 中文字符数
        if DOC_PATH.search(fp) and zh >= 30:  # 报告/文档路径 + 够多中文叙述(30=一页讲稿量,小修改不触发)
            hit = True
    if not hit:
        sys.exit(0)

    # 防抖(避免连续写多页报告每次注入)
    try:
        import time
        now = time.time()
        if LOCK.exists() and now - float(LOCK.read_text().strip() or 0) < DEBOUNCE_SEC:
            sys.exit(0)
        LOCK.write_text(str(now))
    except Exception:
        pass

    msg = (
        "【humanizer 自检 · 命中报告/文档/PPT 中文产出】定稿这段叙述内容前,调用 `humanizer-zh` skill 去 AI 味"
        "(夸大象征 / 宣传腔 / 以 -ing 结尾的浅层分析 / 模糊归因 / 破折号滥用 / 三段式法则 / AI 高频词 / 否定式排比 / 过多连接短语)。"
        "仅对**给人读的中文叙述**(报告正文 / 文档 / PPT 讲稿 / 邮件)用;代码 / 数据 / 表格 / 事实数字 / 基因名不过。"
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": msg}}, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
