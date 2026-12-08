# -*- coding: utf-8 -*-
"""PreToolUse hook: 改/替换 PPT 文件遇锁时的处理指引注入

触发: PreToolUse Bash/PowerShell, 命令涉及对 .pptx 的写入/替换/移动/保存
  (python-pptx / os.replace / shutil.move / mv / copy / SaveAs / prs.save 目标含 .pptx)

每次匹配注入一次。注入方式 = stdout JSON additionalContext。

Why: 2026-08-07 改 20260807Talk云端.pptx 时,文件被 Microsoft PowerPoint(POWERPNT.EXE)
打开着,os.replace/mv/rm 全报 Permission denied / "Device or resource busy",
Restart Manager 查不到句柄(独占写锁), 杀 WPS / 百度网盘无效, 直到停掉 POWERPNT 才释放。
用户明确要求把它写成 hook: 以后改 PPT 遇到锁,直接停掉占用进程再重试,不必反复试错。
Trust 边界: hook 只注入"先确认无未保存改动→taskkill POWERPNT→重试"的指引,不自动杀进程;
真正执行仍由 agent 视用户状态判断(保留人工审核,不绕过)。
"""
import json, sys, re
from pathlib import Path

try:  # Windows python 默认 GBK,Claude Code 喂 UTF-8 → 强制 UTF-8 避免乱码
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

# 匹配 "写/替换 .pptx 文件" 的意图: python-pptx 保存、os.replace/move、shutil.move、mv/cp、SaveAs
WRITE_INTENT = re.compile(
    r'(\.pptx|\.PPTX)'                        # 目标含 pptx
    r'|(prs\.save|Presentation\.save|\.saveas|\.SaveAs)'
    r'|(os\.replace|os\.remove|os\.rename)'
    r'|(shutil\.(move|copy2|copy|replace))'
    r'|((\bmv\b|\bcp\b|\brm\b)\s+[^\n]*\.pptx)',
    re.IGNORECASE,
)

# 明确是尝试写入/替换(排除只读预览、查询)
READ_ONLY_HINT = re.compile(
    r'(Presentations\.Item|Slides\.Item|slides\[|\.Slides\.Count|'
    r'Open\(.*ReadOnly|ReadOnly=True|prs = Presentation|Presentation\(.*\)\.slides|'
    r'inspe|preview|查看|读取|只读|export.*pdf|ExportAsFixedFormat|\.Count)',
    re.IGNORECASE,
)

GUIDE = """\
[ppt_file_lock_check] 检测到对 .pptx 的写入/替换操作。若目标文件被 PowerPoint / WPS 打开,
os.replace/mv/rm/prs.save 会报 PermissionError 或 "Device or resource busy",且 Restart Manager
查不到句柄(独占写锁)。处理顺序(2026-08-07 实证):

1. 先确认目标文件当前是否被占用: 文件是否正被用户在 PowerPoint/WPS 打开?
   若用户开着且有未保存改动,先让用户保存/关闭,切勿擅自杀进程重写(保留人工审核)。
2. 直接替换失败(报 Permission/dbusy)时,结束占用进程再重试:
   PowerShell:  Stop-Process -Name POWERPNT -Force   (Microsoft PowerPoint)
   PowerShell:  Stop-Process -Name wps -Force,wpscloudsvr -Force   (WPS 云并发时也可能锁)
   ※ 根因通常是 POWERPNT.EXE(WPS 或百度网盘未必是锁源),先杀 PowerPoint。
3. 先保存到临时文件再替换: prs.save(tmp.pptx) → taskkill → os.replace(tmp, target)。
4. 替换后用 Presentation(target) 重新打开核对页数/目标页内容,并导出目标页 PNG 视觉验收。
"""


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    event = data.get('hook_event_name', '')
    if event == 'PreToolUse':
        ti = data.get('tool_input', {}) or {}
        text = '\n'.join([
            str(ti.get('command', '')),
            str(ti.get('cmd', '')),
            str(ti.get('file_path', '')),
            str(ti.get('path', '')),
            str(ti.get('new_string', '') or ti.get('content', '') or ti.get('prompt', '')),
            json.dumps(ti, ensure_ascii=False)[:6000],
        ])
    else:
        sys.exit(0)

    if not text or not WRITE_INTENT.search(text):
        sys.exit(0)
    if READ_ONLY_HINT.search(text):
        sys.exit(0)

    out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": GUIDE}}
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
