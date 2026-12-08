#!/usr/bin/env python
"""Translate Kimi Code CLI hook payloads to the shared Claude/Codex hook shape.

Kimi Code CLI hooks (Beta) already use the Claude-style contract: JSON on
stdin, exit code 0 = allow (non-empty stdout is appended to the model
context), exit code 2 = block (stderr is fed back to the model). The shared
AI-Agent-Hub hooks emit a JSON envelope with
``hookSpecificOutput.additionalContext``; this adapter unwraps that envelope
so Kimi receives clean plain-text context instead of a raw JSON blob.

Like the Hermes adapter it is local-only: it starts one reviewed sibling
hook, passes JSON over stdin/stdout, and never performs network I/O.

Configured in kimi-code ``config.toml`` as::

    [[hooks]]
    event = "SessionStart"
    command = '"<python>" "%USERPROFILE%/Documents/GitHub/AI-Agent-Hub/hooks/kimi_hook_adapter.py" --target session-memory'
    timeout = 30
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any
_DSH_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 2026-11-12: 子进程不弹控制台窗口

TARGETS = {
    "session-memory": "session_memory_check.py",
    "memory-update": "memory_update_reminder.py",
    "drawing-standards": "drawing_standards_check.py",
    "image-host": "image_host_reminder.py",
    "fork-prompt": "fork_prompt_reminder.py",
    "imitate-figure": "imitate_figure_reminder.py",
    "enrichment-terms": "enrichment_term_check.py",
    "humanizer": "humanizer_reminder.py",
    "ppt-standards": "ppt_standard_check.py",
    "anti-hallucination": "anti_hallucination_reminder.py",
    "answer-format": "answer_format_reminder.py",
    "url-format": "url_format_reminder.py",
    "zotero-first": "zotero_first_reminder.py",
    "hpc-parallel": "hpc_parallel_check.py",
    "weixin-source-label": "weixin_source_label_check.py",
    "memory-size": "codex_memory_size_check.py",
    "report-navigation": "report_navigation_reminder.py",
}

KIMI_MEMORY_TARGET_NOTE = """【Kimi 记忆目标澄清】

本 hook 里所有 `memory` / `记忆` / `写进 memory` 都指 AI-Agent-Hub 的跨模型共享记忆库
(`C:/Users/yh109/Documents/GitHub/AI-Agent-Hub/memory/`),
不是 Kimi Work 自己的 vault 记忆。除非用户明确说"Kimi 记忆",否则读记忆、写记忆、
拆分 memory 文件、同步 `MEMORY.md` 索引,都只操作这套共享记忆库。"""


def _configure_stdio() -> None:
    for stream, kwargs in (
        (sys.stdin, {"encoding": "utf-8", "errors": "replace"}),
        (sys.stdout, {"encoding": "utf-8"}),
        (sys.stderr, {"encoding": "utf-8"}),
    ):
        try:
            stream.reconfigure(**kwargs)
        except Exception:
            pass


def _read_payload() -> dict[str, Any]:
    try:
        value = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _normalize_tool_input(value: Any) -> dict[str, Any]:
    """Map Kimi tool argument names onto the Claude-style names the shared
    hooks expect (``file_path`` for Write/Edit, ``command`` for Bash)."""
    tool_input = dict(value) if isinstance(value, dict) else {}
    if "path" in tool_input and "file_path" not in tool_input:
        tool_input["file_path"] = tool_input["path"]
    return tool_input


def to_shared_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Kimi's payload already uses snake_case Claude-style fields; pass the
    known ones through and tag the source agent."""
    shared: dict[str, Any] = {
        "hook_event_name": str(payload.get("hook_event_name") or ""),
        "cwd": str(payload.get("cwd") or ""),
        "session_id": str(payload.get("session_id") or ""),
        "tool_name": str(payload.get("tool_name") or ""),
        "tool_input": _normalize_tool_input(payload.get("tool_input")),
        "_agent_source": "kimi",
    }
    if "prompt" in payload:
        shared["prompt"] = str(payload.get("prompt") or "")
    if "source" in payload:
        shared["source"] = str(payload.get("source") or "")
    return shared


def emit_kimi_response(stdout: str, stderr: str, returncode: int, target: str) -> int:
    """Convert the shared hook's Claude-style JSON envelope into what Kimi
    understands: plain stdout text becomes context; exit 2 blocks with the
    reason on stderr."""
    text = stdout.strip()
    context = ""
    deny_reason = ""

    if text:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            specific = data.get("hookSpecificOutput")
            if isinstance(specific, dict):
                ctx = specific.get("additionalContext")
                if isinstance(ctx, str) and ctx.strip():
                    context = ctx.strip()
                if specific.get("permissionDecision") == "deny":
                    deny_reason = str(
                        specific.get("permissionDecisionReason") or "Blocked by shared hook."
                    )
            if not context and isinstance(data.get("context"), str) and data["context"].strip():
                context = data["context"].strip()
            if not deny_reason and (data.get("decision") == "block" or data.get("action") == "block"):
                deny_reason = str(data.get("reason") or data.get("message") or "Blocked by shared hook.")
        else:
            # Plain-text output: Kimi appends it to context verbatim.
            context = text

    if target == "session-memory" and context:
        context = f"{context}\n\n{KIMI_MEMORY_TARGET_NOTE}"

    # Blocking wins: child exit code 2 or an explicit deny decision.
    if returncode == 2 or deny_reason:
        reason = deny_reason or stderr.strip() or "Blocked by shared hook."
        sys.stderr.write(reason + "\n")
        return 2

    if context:
        sys.stdout.write(context + "\n")
    if stderr and returncode not in (0,):
        sys.stderr.write(stderr)
    return 0


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=sorted(TARGETS))
    args = parser.parse_args()

    payload = _read_payload()
    shared_payload = to_shared_payload(payload)
    script = Path(__file__).with_name(TARGETS[args.target])
    if not script.is_file():
        # Fail open: never break the agent loop over a missing hook script.
        sys.stderr.write(f"kimi_hook_adapter: missing target {script.name}\n")
        return 0

    try:
        completed = subprocess.run(
            [sys.executable, str(script)],
            input=json.dumps(shared_payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        
            creationflags=_DSH_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        sys.stderr.write(f"kimi_hook_adapter: {script.name} timed out\n")
        return 0

    return emit_kimi_response(completed.stdout, completed.stderr, completed.returncode, args.target)


if __name__ == "__main__":
    raise SystemExit(main())
