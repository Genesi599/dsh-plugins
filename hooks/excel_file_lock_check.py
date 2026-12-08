# -*- coding: utf-8 -*-
"""PreToolUse hook: 写/替换 .xlsx 文件遇 EXCEL.EXE 占用时的处理指引注入

触发: PreToolUse Bash/PowerShell, 命令涉及对 .xlsx/.xlsm/.xls 的写入/替换/移动/保存
  (openpyxl / pandas to_excel / os.replace / shutil.move / mv / cp / rm 目标含 .xlsx)

每次匹配注入一次。注入方式 = stdout JSON additionalContext。

Why: 2026-08-13 生成"视网膜疾病基因调研_vs_RPE_DEG_20260813.xlsx"后, 第二次更新时
openpyxl 保存报 PermissionError [Errno 13] —— 用户正用 Microsoft Excel(EXCEL.EXE)
打开着该文件, 只能另存 v2/v3 新文件名, 旧版残留 + ~$ 锁文件。
用户明确要求: "正用Excel打开着, 下次遇到这种情况你自己关掉, 保存新版后再打开, 写成hook"。
与 PPT 版(ppt_file_lock_check.py, 保留人工审核)不同, Excel 场景用户已授权:
检测到 EXCEL.EXE 占用 → 直接结束进程 → 保存 → 用 Excel 重新打开新版。
Trust 边界: hook 只注入指引文本, 不自动杀进程; 执行由 agent 按此指引完成。
"""

import json
import re
import sys

try:  # Windows python 默认 GBK, 强制 UTF-8 避免乱码
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# 匹配"写/替换 .xlsx 文件"意图（csv 仅在有明确写入函数时才算）
WRITE_INTENT = re.compile(
    r"(\.xlsx|\.xlsm|\.xls)"
    r"|(wb\.save|workbook\.save|openpyxl\.load_workbook.*save|\.to_excel\(|\.to_csv\(|csv\.writer)"
    r"|(os\.replace|os\.remove|os\.rename)"
    r"|(shutil\.(move|copy2|copy|replace))"
    r"|((\bmv\b|\bcp\b|\brm\b)\s+[^\n]*\.xlsx)",
    re.IGNORECASE,
)

# 排除只读/读取操作
READ_ONLY_HINT = re.compile(
    r"(read_excel|read_csv|load_workbook\(.*read_only|inspe|preview|查看|读取|只读|"
    r"\.iter_rows|\.values|ExportAsFixedFormat|\bhead\(|\bshape\b|print\()"
    r"|(^|\s)(ls|dir|Get-ChildItem|grep|find|rg|where|file)\s",
    re.IGNORECASE,
)

GUIDE = """\
[excel_file_lock_check] 检测到对 .xlsx/.csv 的写入/替换操作。若目标文件正被 Microsoft Excel
(EXCEL.EXE) 打开, wb.save / to_excel / os.replace / mv 会报 PermissionError [Errno 13]。
处理流程(2026-08-13 用户明确授权"你自己关掉, 保存新版后再打开", 无需再问):

1. 保存/替换失败(或预判会失败)时, 先确认占用源:
   PowerShell:  Get-Process EXCEL -ErrorAction SilentlyContinue | Select Id,ProcessName,MainWindowTitle
   只有 EXCEL.EXE 会锁 .xlsx; WPS(wps/wpscloudsvr) 和网盘同步也可能锁, 一并检查。
2. 确认 EXCEL.EXE 占用后, 直接结束进程(用户已授权):
   PowerShell:  Stop-Process -Name EXCEL -Force
   ※ 注意: 这会关闭用户所有 Excel 窗口; 若用户正在编辑其他未保存的 Excel,
     先在指引/汇报里提示"已关闭 Excel(含可能未保存的其他工作簿)"。
3. 结束进程后重试保存(优先原文件名, 不再另存 v2/v3 后缀):
   wb.save(target) 或 os.replace(tmp, target); 替换后删除 ~$ 锁文件残留。
4. 保存后用 Excel 重新打开新版, 让用户可直接查看:
   PowerShell:  Start-Process excel -ArgumentList '"<绝对路径>\"'
   或 Python:   os.startfile(r"D:\\...\\file.xlsx")
5. 重新打开后核对: sheet 数 / 目标 sheet 行数 / 关键单元格, 确认新版内容正确。
※ 临时文件名(如 %TEMP% 下的脚本产物)被占用同理处理; .pptx 锁走 ppt_file_lock_check。
"""


def main():
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        sys.exit(0)

    event = data.get("hook_event_name", "")
    if event != "PreToolUse":
        sys.exit(0)
    ti = data.get("tool_input", {}) or {}
    text = "\n".join([
        str(ti.get("command", "")),
        str(ti.get("cmd", "")),
        str(ti.get("file_path", "")),
        str(ti.get("path", "")),
        str(ti.get("new_string", "") or ti.get("content", "") or ti.get("prompt", "")),
        json.dumps(ti, ensure_ascii=False)[:6000],
    ])
    if not text or not WRITE_INTENT.search(text):
        sys.exit(0)
    if READ_ONLY_HINT.search(text):
        sys.exit(0)

    out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": GUIDE}}
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
