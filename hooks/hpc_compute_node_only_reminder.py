# -*- coding: utf-8 -*-
"""PreToolUse hook：服务器重活必须提交计算节点，禁止在登录节点跑（2026-11-18 用户令）。

2026-12-07 升级：从「只注入提醒」改为「直接 deny」。
Why：当天两次在登录节点用 nohup 跑 R/Python（CellChat 重算、全量矩阵扫描），
hook 只注入了提醒、命令照样执行，用户明确要求「不能在登陆节点直接跑，写成 hook」。
提醒拦不住，说明必须机械阻断。

触发条件（同时满足）：
  1) 命令通过 ssh 连到集群主机（lab / todo / todo-new / cluster / login*）
  2) 远端命令里出现重计算特征：python / Rscript / conda run / nohup / 跑 .sh /
     nextflow / snakemake / bwa / STAR / samtools / cellranger 等
  3) 命令里没有调度器关键字（qsub / sbatch / bsub / qstat / qdel / pbsnodes / squeue）

放行例外（避免误伤）：
  - 纯文件写入：heredoc / cat > / tee / Set-Content / Out-File 且无后台执行标记
  - 纯传输：scp / rsync 且无 nohup / 后台符
  - 命中调度器关键字（说明已经写成作业提交）
  - 命令里带显式放行标记 `# ALLOW_LOGIN_NODE: <理由>`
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

SSH_HOST = re.compile(r"\bssh\b[^\n;|&]*\b(lab|todo|todo-new|cluster|login\d*)\b", re.I)
HEAVY = re.compile(
    r"(?:\bpython3?\b|\bRscript\b|\bconda\s+run\b|\bnohup\b|"
    r"\b(?:p?bash|sh)\s+\S+\.sh\b|\./\S+\.sh\b|"
    r"\bnextflow\b|\bsnakemake\b|\bbwa\b|\bSTAR\b|\bsamtools\b|\bbowtie2?\b|"
    r"\bcellranger\b|\bspaceranger\b|\bhisat2\b|\bfeatureCounts\b|\bplink\b|\bgatk\b|"
    r"\bperl\s+\S+\.pl\b|\bjulia\b|\bmonocle\b|\bseurat\b|\bCellChat\b)",
    re.I,
)
SCHED = re.compile(
    r"\b(qsub|qstat|qdel|qhold|qmod|qrls|pbsnodes|sbatch|squeue|scancel|bsub|bjobs)\b", re.I)
# 只是在写文件（不是执行重计算）
WRITE_ONLY = re.compile(
    r"(cat\s*>\s*\S+|cat\s*>>\s*\S+|\btee\s+\S+|Set-Content|Out-File|<<\s*'?\w+)", re.I)
# 后台/立即执行标记：与 WRITE_ONLY 同时出现时不放行
EXEC_BG = re.compile(r"(\bnohup\b|\bsetsid\b|&\s*$|&\s*;|\|\s*(p?bash|sh)\b)", re.I)
ALLOW_MARK = re.compile(r"#\s*ALLOW_LOGIN_NODE\s*[:：]", re.I)

RULE = (
    "【禁止在登录节点跑计算 · 用户令 2026-11-18 / 2026-12-07】\n"
    "这条命令会在集群登录节点（mgt）上直接执行重计算，已拦截。\n"
    "登录节点只做：`ls` `cat` `df` `qstat` `pbsnodes` `scp`、写脚本、编辑文件。\n\n"
    "**正确做法**：写成 PBS 作业再 `qsub` 提交。\n"
    "1. 写 `xxx.pbs`：`#PBS -N <名>` / `#PBS -l nodes=1:ppn=8` / `#PBS -l mem=32gb` / "
    "`#PBS -j oe` / `#PBS -o <日志绝对路径>` / `#PBS -d <工作目录>`，正文先 `source` conda 再跑分析；\n"
    "2. 独立子任务（按样本 / 参数 / 区间）拆 job array：`#PBS -t 1-N`，用 `${PBS_ARRAYID}` 取索引；\n"
    "3. 有依赖用 `qsub -W depend=afterok:<前置作业号>`；\n"
    "4. 并发 `K` 取 `min(独立任务数, 空闲节点 + 可调度部分节点)`，写 `qsub -t 1-N%K`，"
    "不要凭感觉写低并发；\n"
    "5. 提交后 `qstat -u $USER` 核对 `exec_host` 是 `nodeXX` 而不是 `mgt`。\n\n"
    "提交前先实测容量：`ssh lab \"pbsnodes -a | head -40; qstat -Q; df -h /dellstorage09\"`。\n"
    "`qsub` 报 15134（Pbs Server too busy）时**等待并重试**，不要退化成登录节点直跑。\n\n"
    "确属轻量操作被误判时，在命令里加注释 `# ALLOW_LOGIN_NODE: <理由>` 再执行。"
)


def deny(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        },
        "decision": "block",
        "reason": reason,
    }, ensure_ascii=False))
    sys.exit(0)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict):
        return

    ti = data.get("tool_input") or {}
    if not isinstance(ti, dict):
        return
    text = "\n".join(
        str(ti.get(k, "")) for k in ("command", "cmd", "script", "content", "new_string")
    )
    if not text:
        return

    if ALLOW_MARK.search(text):
        return
    if not SSH_HOST.search(text):
        return
    if SCHED.search(text):
        return                      # 已经是作业提交，放行
    if not HEAVY.search(text):
        return                      # 没有重计算特征

    write_only = bool(WRITE_ONLY.search(text))
    exec_bg = bool(EXEC_BG.search(text))
    if write_only and not exec_bg:
        return                      # 只是在写脚本文件，不是执行

    deny(RULE)


if __name__ == "__main__":
    main()