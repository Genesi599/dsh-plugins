# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：填 Word/PDF 表单前先 dump 结构 + 算空间预算，别逐字段试错。

Why（2026-11-16 用户原话）：
「怎么填个表费那么多时间」——给学业奖学金审批表填字，从 1 页变成 2/4 页，
我连续 30+ 轮逐个试（改字号、改行距、改 trHeight、改段距、改边距…），
每次只改一处再渲染，全都没有落到「先看清结构 + 算清预算」上。
最后真正有效的三步只用了一轮就完成：删格内纯空白段（省 40–70pt）
→ 该行 trHeight 从 141.6pt 降到 120pt → 正文段自建 spacing（line=400）。

触发场景：prompt 出现填表/审批表/申报表/申请表/表单等词。
"""

import json
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

KEYWORDS = (
    '填表', '表单', '审批表', '申报表', '申请表', '登记表', '表格填', '填一下',
    '填好', '填写', 'word 表', 'docx 表', 'pdf 表', '一页', '不要换页', '别换页',
)

MSG = (
    "【填表单硬规则 · 2026-11-16 用户令「怎么填个表费那么多时间」】\n"
    "**第一步不是改，是 dump 结构**：一次性把表格行/列/tc/段落数、每行 trHeight(hRule)、"
    "每段 spacing(line/before/after)、空段位置、每格 tcW 全部打印出来。再算一次空间预算："
    "页面 842pt − 上下边距 144pt = 698pt 可用，表格实高 = Σ max(trHeight, 内容高)，"
    "差额就是能填多少字。**禁止逐个字段试错**（这次 30+ 轮全耗在这）。\n"
    "**四条必守**：\n"
    "1. 别用 python-docx 保存（重存即改版式，1 页变 2 页）→ 原地改 `word/document.xml`（zip 只换该条目）或走 Word COM。\n"
    "2. 省空间优先级：**删格内纯空白段**（每段 10pt 行高 + 23.4pt 段后距，删 2=67pt）> 下调该行 trHeight > 缩字号（**用户不许缩字号/行距**）。"
    "`trHeight` 是 atLeast 时行高 = max(最小值, 内容)：内容顶住时改 trHeight 无效。\n"
    "3. 正文段必须**自建 pPr**：`spacing line=400 lineRule=exact before=0 after=0` + `jc=both` + `ind firstLine=420`。"
    "复制签名段 pPr 会继承 `line=200`（10pt）把正文压扁。签名行段前距 ≥20pt，否则贴正文。\n"
    "4. 多格字段（身份证）**按 tc 顺序填**并跳过标签格/vMerge 格，不要按 grid 列号——列号遇 gridSpan 会重复写入同格。\n"
    "**验证只认真实渲染**：Word COM `SaveAs2(pdf, 17)` → `fitz` 数页 + 读每页 blocks 最大 y（>770 就是换页了）。\n"
    "**先让页数在临时副本上跑通，再落正式文件**；每轮只改一处也要先算清「这处能省多少 pt」。"
)


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    prompt = str(data.get('prompt') or '')
    low = prompt.lower()
    if not any(k in low for k in KEYWORDS):
        sys.exit(0)
    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()