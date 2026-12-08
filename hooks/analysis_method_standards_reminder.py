# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：涉及分析方法/流程/参数的请求，提醒"先对齐近几年高分文献的标准做法"。

用户令 2026-11-05：「当 agent 选择分析方法的时候要始终想着和近几年高分文献中的标准做法保持一致」。

为什么用条件触发而不是每轮无条件注入：
- 这条规则只在**做分析**时才有意义（应用开发/日常类会话每轮注入纯属浪费 context）；
- 关键词只收科研分析专用词（单细胞/差异表达/富集/QC/归一化/批次/pipeline…），
  不收泛化的"分析"二字，避免"分析一下这个 bug"之类误触发。

输入：stdin JSON {hook_event_name, prompt, cwd, _agent_source}
输出：additionalContext（仅命中时）
"""
from __future__ import annotations

import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# ① 方法/流程/参数类说法
METHOD = (
    r"(?:分析方法|分析流程|分析策略|方法学|方法选择|选(?:用|什么)方法|用什么方法|怎么分析|如何分析|"
    r"参数(?:怎么|如何)?(?:选|设|定)|阈值(?:怎么|如何)?(?:选|设|定)|"
    r"pipeline|流程设计|标准化流程|分析方案|建模方法|统计方法|检验方法)"
)

# ② 具体科研分析任务（组学/影像/统计/实验数据）
TASK = (
    r"(?:单细胞|scRNA|scRNA-?seq|snRNA|空间转录组|spatial|"
    r"差异表达|差异基因|DEG|DESeq|edgeR|limma|"
    r"富集分析|GO富集|KEGG|GSEA|GSVA|ssGSEA|"
    r"聚类|分群|clustering|降维|UMAP|tSNE|PCA|"
    r"细胞注释|细胞类型注释|annotation|"
    r"拟时序|轨迹分析|pseudotime|trajectory|"
    r"细胞通讯|cell-?cell|cellphonedb|cellchat|"
    r"QC|质控|归一化|normalization|标准化(?:数据|表达)|"
    r"批次校正|批次效应|batch(?: correction| effect)?|harmony|integration|整合|"
    r"生存分析|COX|Kaplan|免疫浸润|CIBERSORT|xCell|"
    r"bulk.?RNA|转录组|蛋白组|代谢组|甲基化|ATAC|ChIP|"
    r"CRISPR|MAGeCK|流式|flow ?cytometr|免疫组化|IHC|qPCR|Western|"
    r"GWAS|孟德尔|Mendelian|meta.?分析)"
)

TRIGGER = re.compile(rf"(?:{METHOD}|{TASK})", re.IGNORECASE)

MSG = (
    "【分析方法须对齐高分文献标准做法 · 用户明确规则 2026-11-05】"
    "这条请求涉及分析（方法 / 流程 / 参数 / 组学分析）。用户令：**选择分析方法时要始终想着和近几年高分文献中的标准做法保持一致**。\n"
    "动手前按这个顺序：\n"
    "1) **先查本机既有规范**：`skills/` 里对口的 skill（`scanpy` / `bulk-rnaseq` / `pydeseq2` / `mageck` / `flowkit` / `scientific-figure-design` 等）"
    "与 memory 专题（`environment_*`、对应项目 memory）——它们已沉淀过标准流程，别另起一套；\n"
    "2) **再对齐文献**：确认近 3–5 年同类型数据的高分文献（Nature/Cell/Science 子刊、领域顶刊）标准做法——"
    "QC 阈值、归一化、批次校正、聚类 resolution、差异检验方法、富集背景与多重检验校正等，"
    "**不要凭习惯或旧版默认值**；\n"
    "3) **参数要有依据**：每个关键参数写明来源（文献 / 官方推荐 / 本机既有规范），拿不准的标「待核」；\n"
    "4) **偏离主流必须说明理由**（数据特性 / 物种 / 样本量 / 平台差异），并说明偏离的影响；\n"
    "5) **汇报口径**：给出「方法 + 关键参数 + 依据来源」，不要只给结果数字。"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not TRIGGER.search(prompt):
        return
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": MSG,
                }
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
