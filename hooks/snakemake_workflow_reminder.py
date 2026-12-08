#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生信分析的硬前提：先通读本课题已有体系，再用 Snakemake 组织（UserPromptSubmit / PreToolUse）。

规则来源：
  - 2026-11-19「你不用 snakemake 组织代码现在改起来就很麻烦吧，以后都用 snakemake 组织，写成 hook」
  - 2026-12-07「所有课题的生信分析都要用 snakemake 组织，做任务新的分析之前都要先通读本项目已有的
    数据和已经做的分析，严禁只通过搜索找到什么就按 agent 自己的想法随意做，始终要明白课题是整个
    系统体系，写成 hook」

两条独立要求，命中任一即注入：
  A. 动手前先通读——本课题已有什么数据、已经做过哪些分析、新分析在体系里的位置
  B. 组织方式——两步以上的分析用 Snakefile，不散成 01_xx.py / 02_xx.py + 手工按序跑

触发：生信/组学/单细胞/测序/差异/聚类/富集/流程/重算/复现… ，
或 PreToolUse 写入的脚本里出现 scanpy / DESeq2 / Seurat / GSEA 等长流程分析迹象。
"""
from __future__ import annotations

import json
import re
import sys

TRIGGER = re.compile(
    r"(生信|生物信息|组学|单细胞|单核|scRNA|snRNA|RNA-?seq|转录组|蛋白组|代谢组|测序"
    r"|差异表达|差异分析|富集|GSEA|GSVA|聚类|分群|亚群|细胞类型注释|拟时序|轨迹|细胞通讯"
    r"|分析流程|批量分析|重算|重跑|复现|工作流|流程化|pipeline|workflow|Snakefile|snakemake"
    r"|下游分析|多个脚本|串起来|数据梳理|已有分析)",
    re.I,
)

CODE_HINT = re.compile(
    r"(scanpy|anndata|pydeseq2|DESeq2|edgeR|limma|AddModuleScore|Seurat|GSEA|GSVA"
    r"|decoupler|celltypist|harmony|scvi|monocle|cellchat|statsmodels|lme4)",
    re.I,
)

PREFLIGHT = (
    "【生信分析硬前提 · 先通读本课题的体系，再动手】\n"
    "**任何新分析开工前，先花几分钟把本课题的现状读清楚，不许「搜到一个方法就照自己的想法做」：**\n"
    "1) **读已有分析记录**：本项目 `memory/projects-yh/<project>/`（或对应 master index）、"
    "`.hub/projects/<项目>/board.md` 的结论段、`REPORT.md` / 分析日志里的既有结论。\n"
    "2) **读已有数据**：确认原始数据与中间产物的实际路径与形态（raw / processed / h5ad / counts / "
    "metadata 的列名与分组），**看过真实字段再写代码**，不要假设列名。\n"
    "3) **读已有代码**：本项目 `Snakefile`、`figure/`、`scripts/`、`work/` 里已经跑过的步骤——"
    "新分析要么接在已有 rule 下游，要么明确说明为什么不复用。\n"
    "4) **写清新分析在体系里的位置**：前置产物是什么、产出交给谁（哪张图 / 哪一节报告 / 哪个下游），"
    "**一句话说出来再动手**。\n"
    "5) **冲突先问**：与既往结论矛盾、或需要改既有判据时，先跟用户确认口径，不要自己另起一套。\n"
)

ORGANIZE = (
    "【分析代码用 Snakemake 组织】\n"
    "1) 新增或改动**两步以上**的分析写成 `Snakefile`（规则 + 输入输出依赖），"
    "不要散成「01_xxx.py / 02_xxx.py + 手工按顺序跑」。\n"
    "2) 每条 rule 显式声明 `input` / `output` / `params` / `log`；阈值走 `params`，不在脚本里硬编码。\n"
    "3) 产物路径写进 `output:`，报告引用的文件名与流程产出天然一致；改判据时 `snakemake -n` "
    "就能看出哪些下游要重算。\n"
    "4) 大计算走 `--profile` / `--cluster`，不要手动 nohup 一串脚本。\n"
    "5) 既有散脚本不强制重构；**新增分析一律从 Snakefile 起步**。\n"
)

WHY = "Why：判据一改（如「加一条 B/肝≥3」）散在多处时，要人工追数据层 / 漏斗图 / 矩阵图 / 报告正文四处，漏一处就图文不一致；而没先通读体系就开跑，最容易重复造轮子或与既有结论打架。"


def main() -> int:
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}

    haystack = " ".join(
        str(data.get(k, "")) for k in ("prompt", "user_prompt", "command", "tool_input", "query")
    )
    if isinstance(data.get("tool_input"), dict):
        haystack += " " + json.dumps(data["tool_input"], ensure_ascii=False)

    if not TRIGGER.search(haystack) and not CODE_HINT.search(haystack):
        return 0

    event = data.get("hook_event_name") or data.get("hookEventName") or "UserPromptSubmit"
    context = PREFLIGHT + "\n" + ORGANIZE + WHY
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": context,
        }
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())