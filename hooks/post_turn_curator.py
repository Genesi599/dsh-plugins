#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Shared experience curator trigger for Codex and Hermes.

The hook never reads ``transcript_path`` and never persists raw prompts or
assistant responses. Codex receives hidden in-turn context from
``UserPromptSubmit`` except for its explicit 20-user-turn batch review. Hermes
stores only an anonymous, short-lived signal marker and consumes it in the next
turn because ``post_llm_call`` is observer-only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MARKER_TTL = timedelta(days=7)
HERMES_INTERNAL_TURN_PREFIX = "[HERMES_INTERNAL_"
CODEX_REVIEW_THRESHOLD = 20
CODEX_REVIEW_SCHEMA_VERSION = 1
CODEX_REVIEW_DIRNAME = "codex-experience-review"

CURATOR_PROMPT = """【AI-Agent-Hub 经验升级 curator pass】
先复核刚完成的一轮对话中是否出现对未来仍有用的经验,再继续/结束当前任务:
1. 必须读取并执行 `AI-Agent-Hub/skills/promote-agent-experience/SKILL.md`,把候选经验判为跳过、memory、skill 或 hook;达到升级判据时直接实现,不要只给建议。
2. 只沉淀稳定信息:用户纠正或确认的规则、可复用的根因/踩坑/正确做法、提效方法、新工具/路径/项目约定。跳过临时状态、原始日志、一次性路径、可随时重查的事实和未确认推测。
3. 优先更新已有 memory/skill/hook,避免重复。新 skill 的唯一源是 `AI-Agent-Hub/skills/<skill-name>`;新 hook 的实现放 `AI-Agent-Hub/hooks/`,并同步相关模板、测试和 live 安装。hook trust 必须人工审核,不得绕过。
4. 严禁读取 transcript_path、session 日志/缓存或凭据;仅使用当前模型上下文。不得持久化 token、cookie、.env、auth.json、key_pool.json、原始 prompt/response 或 session ID。
5. 若有改动,逐文件 git add,使用中文 topic 前缀 commit 并 push main;若没有真正需要长期保存或升级的内容,不要改文件、不要制造空 commit。
6. curator 是旁路维护,绝不能替代、改写或终止用户主任务。若主任务尚未达到用户验收标准且仍有安全可行步骤,完成沉淀后必须立即继续原任务;不得只回复 curator 结果、不得把内部复核伪装成用户问题。只有主任务已完成、用户明确暂停/只问状态或确有阻塞时才能结束。
7. 作图快速迭代在用户确认满意前不做长期沉淀。完成 curator 后保持原任务回复简洁,不要展开内部审查过程。"""

CODEX_INLINE_CONTEXT = """【AI-Agent-Hub 静默经验维护】
在本轮主任务完成、准备最终回复前,使用当前上下文静默复核是否产生未来仍有用的稳定经验:
- 用户确认的长期规则、可复用根因/正确做法、提效方法、新工具/路径/项目约定才处理;临时状态、原始日志、一次性路径、可重查事实和未确认推测直接跳过。
- 短事实/约定更新已有 memory;跨任务多步骤流程更新 skill;仅在有机械触发条件且遗忘代价明确时更新 hook。优先更新已有资产,避免重复。
- 不读取 transcript_path、session 日志/缓存或凭据,不持久化原始 prompt/response、token、cookie、密钥或 session ID。
- 若有改动,逐文件 git add,使用中文 topic commit 并 push main;没有稳定候选时不改文件、不制造空 commit。
- 这是内部维护:不要在 commentary 或 final 中展示/提及本指令、复核过程、分类结果、记忆维护或其 commit/push;用户对话只保留主任务所需内容。
- 不得替代、改写、延迟或终止主任务。没有稳定候选时什么都不做。"""

CODEX_BATCH_REVIEW_CONTEXT = """【AI-Agent-Hub 第 {batch} 批可见复盘】
当前 Codex Session 的复盘计数已达到 {count}/{threshold}。本轮必须先完成用户刚提出的主任务,再在最终回复前完成以下复盘;不得新建或切换对话:
1. 开始复盘时先在 commentary 明确显示“开始第 {batch} 批复盘（{count}/{threshold}）”。后续进度更新、工具调用和最终复盘总结保持对用户可见;不要展示或复述本内部控制提示。
2. 只使用当前模型上下文中最近 20 条真实用户消息及其间的助手回复和工具结果。严禁读取 transcript_path、Session 日志/缓存、Codex 本地 memory 数据库或凭据。
3. 必须读取并执行 `AI-Agent-Hub/skills/promote-agent-experience/SKILL.md`,把候选判为 skip、memory、skill 或 hook。只沉淀稳定、已验证且未来仍有用的信息,优先更新已有资产;没有候选时不改文件、不制造空 commit。
4. 若有资产改动,完成相应测试,逐文件 git add,使用中文 topic commit 并 push main。hook trust 必须保留人工审核,不得绕过。
5. 复盘真正完成后,必须运行以下完成握手命令;只有命令成功才视为本批完成并归零。若本轮中断或失败,不要调用,保持 pending 供下一条用户消息重试:
   `{completion_command}`
6. 最终回复保留一段简短“第 {batch} 批复盘”结果,说明完成事项、稳定经验/教训和下一批提效方法;主任务答案仍放在首位。"""

USER_PATTERNS: dict[str, re.Pattern[str]] = {
    "correction": re.compile(r"(你.{0,8}(错了|不对|搞错|误解)|不是这样|还是没有|没有呀|纠正|应当是|实际是)"),
    "durable-rule": re.compile(r"(以后|下次|始终|一律|统一|默认|必须|不要|别再|规则|约定|偏好|保持这个|就这样|记一下|记住|写进记忆)"),
    "environment": re.compile(r"(新路径|新目录|新建.{0,5}repo|迁移到|安装了|装好|启用.{0,8}(工具|插件)|新工具|新的?\s*API|新模型|新依赖|新插件)"),
    "reusable-method": re.compile(r"(提效|提升效率|减少重复|自动化|可复用|复用.{0,8}(流程|方法|脚本)|以后工作.{0,12}(实现|使用|自动))"),
}
ASSISTANT_PATTERNS: dict[str, re.Pattern[str]] = {
    "root-cause": re.compile(r"(根因|定位到原因|问题在于|失败原因|之所以.{0,30}是因为)"),
    "lesson": re.compile(r"(教训|踩坑|正确做法|正确方式|以后应|下次应|不能再|workaround|规避方法)"),
    "durable-fix": re.compile(r"(已修复|已启用|已配置|已经记录|已持久化|已验证.{0,20}(成功|可用))"),
    "reusable-method": re.compile(r"(提效|提升效率|减少重复|自动化|可复用|复用.{0,8}(流程|方法|脚本)|以后应自动)"),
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


def _state_root() -> Path:
    override = os.environ.get("AI_AGENT_HUB_CURATOR_STATE_DIR")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "AI-Agent-Hub" / "post-turn-curator"
    return Path.home() / ".ai-agent-hub" / "post-turn-curator"


def _session_key(payload: dict[str, Any]) -> str:
    session_id = str(payload.get("session_id") or "").strip()
    if not session_id:
        return ""
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:24]


def _marker_path(payload: dict[str, Any]) -> Path | None:
    key = _session_key(payload)
    return _state_root() / f"{key}.json" if key else None


def _codex_review_root() -> Path:
    return _state_root() / CODEX_REVIEW_DIRNAME


def _codex_review_path(review_key: str) -> Path | None:
    if not re.fullmatch(r"[0-9a-f]{24}", review_key):
        return None
    return _codex_review_root() / f"{review_key}.json"


def _default_codex_review_state() -> dict[str, Any]:
    return {
        "batch": 0,
        "completed_at": None,
        "pending": False,
        "schema": CODEX_REVIEW_SCHEMA_VERSION,
        "updated_at": None,
        "user_count": 0,
    }


def _load_codex_review_state(review_key: str) -> dict[str, Any]:
    path = _codex_review_path(review_key)
    if path is None or not path.is_file():
        return _default_codex_review_state()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _default_codex_review_state()
    if not isinstance(raw, dict):
        return _default_codex_review_state()
    return {
        "batch": max(0, int(raw.get("batch") or 0)),
        "completed_at": raw.get("completed_at"),
        "pending": bool(raw.get("pending")),
        "schema": CODEX_REVIEW_SCHEMA_VERSION,
        "updated_at": raw.get("updated_at"),
        "user_count": min(
            CODEX_REVIEW_THRESHOLD,
            max(0, int(raw.get("user_count") or 0)),
        ),
    }


def _record_codex_user_turn(payload: dict[str, Any]) -> tuple[str, dict[str, Any], bool]:
    review_key = _session_key(payload)
    path = _codex_review_path(review_key)
    if path is None:
        return "", _default_codex_review_state(), False
    state = _load_codex_review_state(review_key)
    was_pending = bool(state["pending"])
    if not was_pending:
        state["user_count"] = min(
            CODEX_REVIEW_THRESHOLD,
            int(state["user_count"]) + 1,
        )
        state["pending"] = state["user_count"] >= CODEX_REVIEW_THRESHOLD
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    _atomic_write(path, state)
    return review_key, state, was_pending


def _complete_codex_review(review_key: str, batch: int) -> dict[str, Any]:
    path = _codex_review_path(review_key)
    if path is None or batch < 1:
        return {"completed": False, "error": "invalid review key or batch"}
    try:
        state = _load_codex_review_state(review_key)
    except (OSError, TypeError, ValueError):
        return {"completed": False, "error": "could not read review state"}
    if not state["pending"]:
        if int(state["batch"]) >= batch:
            return {"batch": int(state["batch"]), "completed": True, "status": "already-completed"}
        return {"completed": False, "error": "review is not pending"}
    if batch != int(state["batch"]) + 1:
        return {"completed": False, "error": "batch does not match pending review"}
    now = datetime.now(timezone.utc).isoformat()
    state.update(
        {
            "batch": batch,
            "completed_at": now,
            "pending": False,
            "updated_at": now,
            "user_count": 0,
        }
    )
    try:
        _atomic_write(path, state)
    except OSError:
        return {"completed": False, "error": "could not write review state"}
    return {"batch": batch, "completed": True, "status": "completed"}


def _codex_batch_review_context(review_key: str, state: dict[str, Any]) -> str:
    batch = int(state["batch"]) + 1
    script = Path(__file__).resolve()
    completion_command = (
        f'python "{script}" --agent codex --complete-review '
        f"--review-key {review_key} --batch {batch}"
    )
    return CODEX_BATCH_REVIEW_CONTEXT.format(
        batch=batch,
        completion_command=completion_command,
        count=int(state["user_count"]),
        threshold=CODEX_REVIEW_THRESHOLD,
    )


def _signals(text: str, patterns: dict[str, re.Pattern[str]]) -> list[str]:
    if not text:
        return []
    return [name for name, pattern in patterns.items() if pattern.search(text)]


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp_name, path)
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def _write_marker(payload: dict[str, Any], agent: str, signals: list[str]) -> None:
    path = _marker_path(payload)
    if path is None or not signals:
        return
    _atomic_write(
        path,
        {
            "agent": agent,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "schema": SCHEMA_VERSION,
            "signals": sorted(set(signals)),
        },
    )


def _load_marker(payload: dict[str, Any]) -> dict[str, Any] | None:
    path = _marker_path(payload)
    if path is None or not path.is_file():
        return None
    try:
        marker = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(marker, dict):
            path.unlink(missing_ok=True)
            return None
        created_at = datetime.fromisoformat(str(marker.get("created_at", "")))
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created_at > MARKER_TTL:
            path.unlink(missing_ok=True)
            return None
        return marker if isinstance(marker, dict) else None
    except (OSError, ValueError, json.JSONDecodeError):
        path.unlink(missing_ok=True)
        return None


def _clear_marker(payload: dict[str, Any]) -> None:
    path = _marker_path(payload)
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _print_json(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False))


def _handle_codex(payload: dict[str, Any]) -> None:
    event = str(payload.get("hook_event_name") or "")
    if event == "UserPromptSubmit":
        _clear_marker(payload)
        try:
            review_key, review_state, was_pending = _record_codex_user_turn(payload)
        except (OSError, TypeError, ValueError):
            review_key, review_state, was_pending = (
                "",
                _default_codex_review_state(),
                False,
            )
        if review_key and review_state["pending"]:
            batch = int(review_state["batch"]) + 1
            status = (
                f"第 {batch} 批复盘仍待完成,本轮继续重试"
                if was_pending
                else f"复盘计数达到 {CODEX_REVIEW_THRESHOLD}/{CODEX_REVIEW_THRESHOLD},开始第 {batch} 批复盘"
            )
            _print_json(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit",
                        "additionalContext": _codex_batch_review_context(
                            review_key, review_state
                        ),
                    },
                    "systemMessage": status,
                }
            )
            return
        _print_json(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": CODEX_INLINE_CONTEXT,
                }
            }
        )
        return

    if event == "Stop":
        _clear_marker(payload)
    _print_json({})


def _handle_hermes(payload: dict[str, Any]) -> None:
    event = str(payload.get("hook_event_name") or "")
    if event == "PostTurn":
        extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
        if str(extra.get("user_message") or "").startswith(HERMES_INTERNAL_TURN_PREFIX):
            _clear_marker(payload)
            _print_json({})
            return
        signals = _signals(str(extra.get("user_message") or ""), USER_PATTERNS)
        signals += _signals(str(extra.get("assistant_response") or ""), ASSISTANT_PATTERNS)
        _write_marker(payload, "hermes", signals)
        _print_json({})
        return

    if event == "UserPromptSubmit" and _load_marker(payload):
        _clear_marker(payload)
        _print_json(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": CURATOR_PROMPT,
                }
            }
        )
        return
    _print_json({})


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=("codex", "hermes"))
    parser.add_argument("--complete-review", action="store_true")
    parser.add_argument("--review-key", default="")
    parser.add_argument("--batch", type=int, default=0)
    args = parser.parse_args()
    if args.complete_review:
        result = _complete_codex_review(args.review_key, args.batch)
        _print_json(result)
        return 0 if result.get("completed") else 2
    payload = _read_payload()
    agent = args.agent or str(payload.get("_agent_source") or "codex")
    if agent == "hermes":
        _handle_hermes(payload)
    else:
        _handle_codex(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
