# -*- coding: utf-8 -*-
"""PreToolUse hook: 写/替换 .pdf 遇阅读器占用时的处理指引注入。

触发: PreToolUse Bash/PowerShell, 命令涉及对 .pdf 的写入/替换/移动/保存
     (fitz/doc.save / os.replace / shutil.move / Move-Item / Copy-Item / Remove-Item)
     且不是只读操作(get_text / get_pixmap / read / Get-Content ...)。

Why（2026-11-27 用户令，proof 校对场景）："下次这种情况你直接关就好，写成 hook"。
当时把修正版 PDF 覆盖 `proof-杨航.pdf` 失败（文件正被阅读器打开），agent 只另存了
`_v2.pdf` 并回一句"你把那个 PDF 关掉后说一声"——把可自动化的动作推给了用户。
用户明确要求：这种情况 agent 自己关掉占用程序再覆盖，不要等用户。

配套工具：`scripts/file_unlock_replace.py`
  python scripts/file_unlock_replace.py --target "<目标.pdf>" --source "<新.pdf>"
  自动按窗口标题/进程名定位占用者 → 温和 taskkill → 强制 → 重试替换（WPS 实测通过）。

Trust 边界: hook 只注入指引文本，不自动杀进程；执行由 agent 调上面的脚本完成。
PPT 走 ppt_file_lock_check（保留人工审核）；Excel 走 excel_file_lock_check。
"""

import json
import re
import sys

try:  # Windows python 默认 GBK，强制 UTF-8 避免乱码
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

WRITE_VERB = re.compile(
    r"(doc\.save|\.save\(|savefig|os\.replace|os\.rename|os\.remove|os\.unlink|shutil\.(move|copy|copy2|replace)"
    r"|Move-Item|Copy-Item|Remove-Item|Rename-Item|New-Item.*\.pdf|Set-Content.*\.pdf"
    r"|add_highlight_annot|insert_pdf|bake|压缩|覆盖|另存|替换)",
    re.IGNORECASE,
)

PDF_HINT = re.compile(r"\.pdf\b", re.IGNORECASE)

READ_ONLY_HINT = re.compile(
    r"(get_text|get_pixmap|search_for|read_bytes|open\([^)]*['\"]rb['\"]|Get-Content|Select-String"
    r"|fitz\.open\([^)]*\)\s*$|只读|读取|查看|预览|\bls\b|\bdir\b|Get-ChildItem)",
    re.IGNORECASE,
)

GUIDE = """\
[pdf_file_lock_check] 检测到对 .pdf 的写入/替换。若目标正被阅读器打开(WPS/Acrobat/Edge/Chrome/
SumatraPDF/Foxit…)，doc.save / os.replace / Move-Item 会报 PermissionError 或「拒绝访问」。

**用户令(2026-11-27)：这种情况直接关掉占用程序再覆盖，不要等用户、不要只另存 _v2 就收工。**

一条命令解决:
  python %USERPROFILE%/Documents/GitHub/AI-Agent-Hub/scripts/file_unlock_replace.py \\
      --target "<目标.pdf>" --source "<新版本.pdf>"
它会: 试替换 → 失败则按「窗口标题含文件名 / 已知查看器进程名」定位占用者 →
taskkill 温和关闭(2 秒后仍在则 /F) → 重试替换(最多 5 轮) → 打印结果。
只解占用不替换: 省略 --source。先看会关谁: 加 --dry-run。

收尾必做:
1. 替换后重新打开校验: 页数、annots 数、批注 title 是否为自己(如 `fitz` 逐页 `page.annots()`)；
2. 确认没有残留 `_v2.pdf` 之类的中间文件(有就删掉，只保留正式名)；
3. 汇报里写清"已关闭哪个程序"，不要写"请你关掉"。

边界: 本 hook 只管 .pdf。.xlsx 走 excel_file_lock_check，.pptx 走 ppt_file_lock_check(保留人工确认)。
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
    if not text or not PDF_HINT.search(text):
        sys.exit(0)
    if not WRITE_VERB.search(text):
        sys.exit(0)
    if READ_ONLY_HINT.search(text) and not re.search(r"(doc\.save|\.save\(|Move-Item|Remove-Item|os\.replace)",
                                                     text, re.I):
        sys.exit(0)

    out = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": GUIDE}}
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()