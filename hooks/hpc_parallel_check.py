# -*- coding: utf-8 -*-
"""Live PBS capacity hook for server-job requests and submissions.

Every real ``qsub`` submission performs a live ``ssh lab`` preflight.  Hermes
also runs it at prompt time for requests that imply a server/PBS job, because
its tool-stage context is not consistently surfaced to the model. The hook
reports fully idle and partially occupied schedulable nodes plus free
shared-storage capacity, so independent work is submitted as a suitably wide
PBS array instead of a habitually narrow serial job.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from paths import MEMORY_DIR
_DSH_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 2026-11-12: 子进程不弹控制台窗口

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


LOCK_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp")
DEBOUNCE_SEC = 300
KEYWORDS = re.compile(r"(\bqsub\b|\bsbatch\b|\bbsub\b|\.pbs\b|#PBS|#SBATCH|PBS_ARRAYID|SLURM_ARRAY)", re.IGNORECASE)
QSUB = re.compile(r"\bqsub\b", re.IGNORECASE)
PROMPT_KEYWORDS = re.compile(
    r"(\bqsub\b|\bsbatch\b|\bbsub\b|\bPBS\b|\bSLURM\b|"
    r"服务器.*(?:任务|作业|提交|队列|并行|节点|分析)|"
    r"(?:任务|作业|提交|队列|并行|节点|分析).*服务器|"
    r"(?:集群|计算节点|PBS队列|PBS作业))",
    re.IGNORECASE,
)


def tool_text(tool_input: dict) -> str:
    return "\n".join(
        str(tool_input.get(key, ""))
        for key in ("command", "cmd", "new_string", "content")
    )


def prompt_text(data: dict) -> str:
    return str(data.get("prompt") or data.get("user_message") or "")


def debounced() -> bool:
    lock = LOCK_DIR / "_hpc_parallel_hook_lock.txt"
    now = time.time()
    try:
        if lock.exists() and now - float(lock.read_text().strip()) < DEBOUNCE_SEC:
            return True
    except Exception:
        pass
    try:
        lock.write_text(str(now))
    except Exception:
        pass
    return False


def run_lab(command: str) -> str:
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "lab", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=12,
        check=False,
    
        creationflags=_DSH_NO_WINDOW,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().replace("\n", " ")
        raise RuntimeError(detail[:240] or f"ssh exited {result.returncode}")
    return result.stdout


def pbs_capacity() -> str:
    try:
        text = run_lab("pbsnodes -a")
        blocks = re.split(r"\n\s*\n", text.strip())
        total = idle = partial = unavailable = 0
        for block in blocks:
            lines = block.splitlines()
            if not lines:
                continue
            fields = {}
            for line in lines[1:]:
                if " = " in line:
                    key, value = line.strip().split(" = ", 1)
                    fields[key] = value
            state = fields.get("state", "")
            jobs = fields.get("jobs", "")
            total += 1
            if state == "free" and not jobs:
                idle += 1
            elif state == "free":
                partial += 1
            else:
                unavailable += 1
        disk = run_lab("df -h /dellstorage09 | tail -1").strip()
        return (
            f"实时PBS节点: 完全空闲 {idle}/{total}; 部分占用但可调度 {partial}; "
            f"不可用/独占 {unavailable}。共享存储: {disk}"
        )
    except Exception as exc:
        return f"实时PBS探测失败: {exc}。先手动执行 `ssh lab \"pbsnodes -a; qstat -Q long; df -h /dellstorage09\"`，再提交。"


def context_for_submission(source: str = "qsub提交前") -> str:
    capacity = pbs_capacity()
    return (
        f"[hpc_parallel_check] **{source}已执行实时容量检查**\n"
        f"{capacity}\n"
        "独立子任务必须优先拆为PBS array或多个作业；数组并发上限 `K` 应尽量接近 "
        "`min(独立任务数, 完全空闲节点 + 可调度部分节点)`。只有输入/输出I/O、临时磁盘或单任务内存 "
        "构成实际瓶颈时才降低K，并在提交日志中写明原因。不要习惯性写低并发（如 `%3`）。"
    )


def generic_context() -> str:
    return (
        "[hpc_parallel_check] 检测到PBS作业。实际执行 `qsub` 前，hook会通过 `ssh lab` 读取 "
        "`pbsnodes -a` 和 `/dellstorage09` 余量；能按样本、文件、染色体或参数独立拆分时，必须使用 "
        "job array并把并发设到当前可用节点允许的较高水平。"
    )


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return
    event = data.get("hook_event_name", "")
    if event == "PreToolUse":
        text = tool_text(data.get("tool_input", {}) or {})
        if not text or not KEYWORDS.search(text):
            return
        if QSUB.search(text):
            message = context_for_submission()
        elif debounced():
            return
        else:
            message = generic_context()
    elif event == "UserPromptSubmit":
        text = prompt_text(data)
        if not text or not PROMPT_KEYWORDS.search(text):
            return
        message = context_for_submission("服务器作业规划前")
    else:
        return

    output = {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": message,
        }
    }
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    main()
