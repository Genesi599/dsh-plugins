# -*- coding: utf-8 -*-
"""PreToolUse / UserPromptSubmit hook：报告与 PPT 正文用词核查。

触发条件（任一）：
  - UserPromptSubmit：prompt 含 报告 / 网页报告 / PPT / 正文 / 写法 / 措辞 / 用词 / 措辞 等词
  - PreToolUse：写含 REPORT.md / md2docsify / build_combined_report / sub_*/REPORT.md 的脚本或文件
防抖：同一 cwd 5 分钟内不重复注入（避免每次工具调用都占 token）。

注入内容：一份可直接执行的词表 + 自造词扫描清单 + 交付前的 grep 命令。

Why（2026-11-17 用户令，两轮）：
用户连续纠正报告用词——「口径」「边界」「判据」这类内部行话、「单管线漏斗」「本轮唯一」
这类自造词与直译词，在转成 PDF 给别人看时都不合适。用户原话：
「写成 hook，下次写报告的时候就要注意」。
第二轮追加（用户原话）：「要明白是给人看的，不是你的内部口径」——
报告读者是没参与分析的导师与同行，不是分析日志；「视角错位」类问题（把一节写成独立研究、
用内部代号 L1a/L2、写「本轮/我这里/我们刚才」）与用词问题同等重要，一并注入。

这些纠正此前只落在 memory 里，靠每次翻记忆；hook 让它在写报告的当轮就出现在上下文里。

注意：本 hook 是提醒层，真正的验收仍要在交付前跑下面的 grep 并让命中数为 0。
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

try:  # hook stdin/stdout 强制 UTF-8（Windows python 默认 GBK）
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

DEBOUNCE_SEC = 300
LOCK_DIR = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp')

PROMPT_KEYS = ('报告', '网页报告', 'PPT', 'ppt', '正文', '写法', '措辞', '用词', '学术', '转成pdf', 'PDF')
PATH_KEYS = ('REPORT.md', 'md2docsify', 'build_combined_report', '_report_config',
             'sub_bulk', 'report/sub_', 'collect_report_figs')

MSG = """【报告用词核查 · 2026-11-17 用户令】报告正文面向 PDF 分发，用学术报告通用词，不造词、不用内部行话。

**替换表（见到左列就改右列）**
| 别用 | 改用 |
|---|---|
| 口径 / 判据 | 判定标准 |
| 边界 | 适用范围与前提 / 方法学限制 |
| 单管线漏斗（single pass 直译） | 逐级筛选流程 |
| 本轮唯一 / 本轮结果 | 本研究中唯一 / 本研究结果 |
| 全过 / 卡在 / 否掉 / 只够 | 全部通过 / 在…步骤终止 / 排除 / 仅支持 |
| 弱通过 | 临界通过 |
| 一路筛到 / 走完 | 经逐级筛选 / 完成 |
| 干净（批次） / 清干净 | 批次纯净 / 清除不完全 |
| 跑（跑一遍、重跑） | 运行 / 重新计算 |
| 管线（管线伪影） | 流程（流程伪影） |
| 罗塞塔石 / 咬合 / 一图讲全 / 硬证据 | 基因 ID 映射参照 / 一致 / 该图同时展示 / 直接证据 |
| 撞色 / 撞名 | 颜色重复 / 名称混淆 |
| 待核 / 待查证 | 尚待验证 / 尚待核对 |
| story / 爆表 / 秒退 | 整体格局 / 占比极高 / 立即失败 |

**自造词自检**：写完每条先问「这个词在领域文献里怎么写」；比喻、拟人、网络腔一律换成统计或生物学表述。

**交付前必跑（命中数须为 0，待核/待查证允许出现在内部草稿）**
grep -nE "口径|判据|边界|单管线|本轮|全过|卡在|否掉|弱通过|干净|跑一遍|管线伪影|罗塞塔|咬合|一图讲全|硬证据|撞色|撞名|story" <报告>.md

**图文一致**：正文数字/分组/方向必须与配图一致；改动措辞不动基因名、数值、padj、PMID、路径。

【读者视角核查 · 同上用户令】报告是给**没参与分析的人**看的（导师、同行、审稿人），不是我的分析日志。

先答三个问题，再动笔：
1. 这段是给读者看的，还是我自己的备忘？——备忘移出正文，放附录或删。
2. 读者没有我的上下文，这句话他能独立读懂吗？——把「刚才那个结果」「上面说的做法」这类指代换成具体对象。
3. 主语是谁？——以研究对象为主语（B 细胞、NID1、肝脏），以本节/本章界定范围。

**必须改掉的四类视角错位**
| 错位 | 例 | 改法 |
|---|---|---|
| 范围说大 | 本研究考察… / 这是一项研究 | 本节要回答的问题是… / 本课题 |
| 内部代号 | L1a、L2、Rec、Ext | 表达、清除后下降、靶细胞受体、外部队列复现 |
| 工作现场词 | 本轮、这次、刚才、我们跑了一遍、我改成了 | 直接陈述结果，或写「本次分析」并使用一次后不再重复 |
| 元话语 | 这一节我要说明、先看这张图、接下来讲 | 删掉，直接给结论 |

**交付前一遍**：遮住节标题读正文，若读不出「研究什么、看到什么、结论是什么」三项，即为不合格。
"""


def _debounce(key: str) -> bool:
    """返回 True 表示应跳过（防抖窗口内）。"""
    try:
        LOCK_DIR.mkdir(parents=True, exist_ok=True)
        # 用确定性哈希：Python 的 hash() 每个进程随机化，会导致防抖永远不生效
        tag = hashlib.md5(str(key).encode('utf-8')).hexdigest()[:12]
        lock = LOCK_DIR / f'report_wording_{tag}.lock'
        now = time.time()
        if lock.exists():
            try:
                if now - float(lock.read_text().strip()) < DEBOUNCE_SEC:
                    return True
            except Exception:
                pass
        lock.write_text(str(now), encoding='utf-8')
    except Exception:
        pass
    return False


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    event = data.get('hook_event_name', '')
    cwd = data.get('cwd') or os.getcwd()
    hit = False

    if event == 'UserPromptSubmit':
        prompt = str(data.get('prompt') or '')
        hit = any(k in prompt for k in PROMPT_KEYS)
    elif event == 'PreToolUse':
        blob = json.dumps(data.get('tool_input') or {}, ensure_ascii=False)
        hit = any(k in blob for k in PATH_KEYS)

    if not hit or _debounce(cwd):
        sys.exit(0)

    print(json.dumps({
        "hookSpecificOutput": {"hookEventName": event, "additionalContext": MSG}
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()