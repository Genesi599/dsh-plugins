# -*- coding: utf-8 -*-
"""hook: 生成"给人看的" Office 文件（xlsx / docx / pptx）前注入交付规范。

Why（2026-11-12 用户两次纠正当场返工）:
  - 第一版桌面汇总 xlsx：整段散文塞进 A 列一个单元格、**未开自动换行**，文字溢出到屏幕外被截断；
    页名还叫「笔记」，用户原话"不要写笔记，感觉怪怪的"。
  - 第二版改用结构化两列表后，为验证换行又去调 Excel COM `ExportAsFixedFormat` 导 PDF，
    该调用挂起 300s+ 无响应，只能 kill 进程。
  用户令：「以后做 excel 之类的给人看的文件都要注意这些问题，写成 hook」。

触发（任一）:
  UserPromptSubmit: prompt 含做表格/Excel/Word/PPT 的产出意图
  PreToolUse      : 命令/脚本里出现 .xlsx/.docx/.pptx 的**写入**动作（to_excel / ExcelWriter /
                    openpyxl save / python-docx / python-pptx）
排除: 只读（read_excel / ExcelFile / head() / 预览）不触发。
防抖 5 分钟（连续迭代同一文件不重复刷屏）。
"""
import json
import os
import re
import sys
import time
from pathlib import Path

try:  # Windows python 默认 GBK，强制 UTF-8
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

LOCK = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp') / '_office_readable_hook_lock.txt'
DEBOUNCE_SEC = 300

# 产出意图（prompt 层，动手前就提醒）
INTENT = re.compile(
    r'((做|写|生成|导|整|弄|输出|帮.{0,2}(做|写|生成|导)).{0,14}'
    r'(excel|xlsx|表格|汇总表|清单表|word|docx|文档|ppt|pptx|幻灯|演示|汇报材料))'
    r'|(放桌面|放.{0,4}桌面)',
    re.IGNORECASE,
)

# 写 Office 文件的动作（命令/脚本层）
WRITE = re.compile(
    r'(\.xlsx|\.xlsm|\.docx|\.pptx)'
    r'|ExcelWriter|to_excel\(|wb\.save|workbook\.save|openpyxl'
    r'|python-docx|from\s+docx|Document\(\)\.save'
    r'|python-pptx|from\s+pptx|Presentation\(\)\.save',
    re.IGNORECASE,
)
# 只读/预览不触发
READONLY = re.compile(
    r'(read_excel|ExcelFile\(|load_workbook\([^)]*read_only|pd\.read_)'
    r'|(\.head\(|\.shape|inspe|preview|预览|查看|读取|只读)',
    re.IGNORECASE,
)

MSG = (
    "【Office 交付规范 · 命中生成 xlsx/docx/pptx】按下面 6 条做，都是被用户当场退回来的点：\n"
    "① **文字必须自动换行**：单元格格式带 `text_wrap: True`，并按字数**保守**设行高"
    "（估算 34 字/行、每行 15pt + 8pt 余量）。**不要靠 Excel 的 AutoFit**——它按英文字宽算，"
    "中文会压成 2 行、文字被截断。\n"
    "② **不要写散文段落**。给人看的表用**结构化两列**：左列条目名（比对对象 / 结论 / 数据来源…），"
    "右列内容。长叙述拆成多条短句，不要一整段塞进一个格子。\n"
    "③ **页名用正经词**：「摘要」「说明」「结论」可以；**不要用「笔记」**——用户原话"
    "「不要写笔记，感觉怪怪的」。\n"
    "④ **文件名和 sheet 名去机器味**：不要后缀堆 `_x_`、不要 `1_`/`2_` 流水号前缀；"
    "用「A与B比对」这种自然写法。\n"
    "⑤ **样式克制统一**：中文统一「微软雅黑」，表体 10pt / 标题 13pt；表头浅灰或浅蓝底 + 细边框即可，"
    "不要花哨模板色。\n"
    "⑥ **不要用 Excel COM `ExportAsFixedFormat` 导 PDF 做换行验证**——实测会挂起 300s+ 无响应，"
    "只能 kill 进程。改用 `openpyxl.load_workbook` 读回，校验 `alignment.wrap_text`、"
    "`row_dimensions[r].height` 与字数估算是否匹配。"
)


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
        blob = ' '.join(str(ti.get(k, '')) for k in ('command', 'content', 'new_string', 'file_path'))
        if WRITE.search(blob) and not (READONLY.search(blob) and not re.search(r'\.(xlsx|docx|pptx)', blob)):
            hit = True

    if not hit:
        sys.exit(0)

    try:  # 防抖
        now = time.time()
        if LOCK.exists() and now - float(LOCK.read_text().strip() or 0) < DEBOUNCE_SEC:
            sys.exit(0)
        LOCK.write_text(str(now))
    except Exception:
        pass

    print(json.dumps(
        {"hookSpecificOutput": {"hookEventName": event, "additionalContext": MSG}},
        ensure_ascii=False,
    ))
    sys.exit(0)


if __name__ == '__main__':
    main()