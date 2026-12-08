#!/usr/bin/env python
"""Translate Hermes shell-hook payloads to the shared Claude/Codex hook shape.

The adapter is intentionally local-only: it starts one reviewed sibling hook,
passes JSON over stdin/stdout, and never performs network or notification I/O.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

TARGETS = {
    "session-memory": "session_memory_check.py",
    "memory-update": "memory_update_reminder.py",
    "figure-split": "figure_split_reminder.py",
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
    "media-link": "media_link_check.py",
    "zotero-first": "zotero_first_reminder.py",
    "wiki-write": "wiki_write_reminder.py",
    "memory-route": "memory_route_reminder.py",
    "ai-query": "ai_query_reminder.py",
    "hpc-parallel": "hpc_parallel_check.py",
    "weixin-source-label": "weixin_source_label_check.py",
    "memory-size": "codex_memory_size_check.py",
    "post-turn-curator": "post_turn_curator.py",
    "report-navigation": "report_navigation_reminder.py",
    "test-session-cleanup": "test_session_cleanup_reminder.py",
}
EVENT_MAP = {
    "on_session_start": "SessionStart",
    "pre_llm_call": "UserPromptSubmit",
    "post_llm_call": "PostTurn",
    "pre_tool_call": "PreToolUse",
    "post_tool_call": "PostToolUse",
}
TOOL_MAP = {
    "terminal": "Bash",
    "patch": "Edit",
    "write_file": "Write",
}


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
    tool_input = dict(value) if isinstance(value, dict) else {}
    if "path" in tool_input and "file_path" not in tool_input:
        tool_input["file_path"] = tool_input["path"]
    return tool_input


def to_shared_payload(payload: dict[str, Any]) -> dict[str, Any]:
    hermes_event = str(payload.get("hook_event_name") or "")
    shared_event = EVENT_MAP.get(hermes_event, hermes_event)
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    tool_name = str(payload.get("tool_name") or "")
    shared: dict[str, Any] = {
        "hook_event_name": shared_event,
        "cwd": str(payload.get("cwd") or ""),
        "session_id": str(payload.get("session_id") or ""),
        "tool_name": TOOL_MAP.get(tool_name, tool_name),
        "tool_input": _normalize_tool_input(payload.get("tool_input")),
        "extra": extra,
        "_agent_source": "hermes",
    }
    if shared_event == "UserPromptSubmit":
        shared["prompt"] = str(extra.get("user_message") or payload.get("prompt") or "")
    return shared


def to_hermes_response(stdout: str) -> dict[str, Any]:
    text = stdout.strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    specific = data.get("hookSpecificOutput")
    if isinstance(specific, dict):
        context = specific.get("additionalContext")
        if isinstance(context, str) and context.strip():
            return {"context": context.strip()}
    if isinstance(data.get("context"), str) and data["context"].strip():
        return {"context": data["context"].strip()}
    if data.get("decision") == "block" or data.get("action") == "block":
        reason = data.get("reason") or data.get("message") or "Blocked by shared hook."
        return {"action": "block", "message": str(reason)}
    return {}


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, choices=sorted(TARGETS))
    args = parser.parse_args()

    payload = _read_payload()
    shared_payload = to_shared_payload(payload)
    script = Path(__file__).with_name(TARGETS[args.target])
    if not script.is_file():
        print(json.dumps({"adapter_error": f"missing target: {script.name}"}))
        return 1

    # custom/hermes-yh (2026-09-13): exec the target IN-PROCESS instead of a
    # child interpreter. The two-process design paid a second Python startup
    # (~80ms measured) on every fire — hpc-parallel hangs off three events per
    # tool cycle, so most of the ~420ms/cycle hook overhead was interpreter
    # startup for a no-match exit that does nothing. run_script (shared with
    # the dispatcher) simulates stdin/stdout, swaps argv for top-level
    # argparse scripts, and isolates exceptions (exit 70); Hermes's outer
    # per-hook timeout still bounds a genuinely hung script.
    from zcode_hook_dispatcher import run_script

    code, out_text, err_text = run_script(str(script), json.dumps(shared_payload, ensure_ascii=False))
    response = to_hermes_response(out_text)
    print(json.dumps(response, ensure_ascii=False))
    if err_text:
        sys.stderr.write(err_text)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
