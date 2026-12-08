# -*- coding: utf-8 -*-
""".docx 被 Word 占用时：定位占用实例 → 关掉它 → 让写入继续回原文件。

用户规则（2026-11-12）：「Word 正占用该文件（PID 16288，旧版）下次遇到这种情况
直接关掉 word 就好，写成 hook」。本脚本就是那条 hook 的执行体。

挂载方式（DSH）：dsh/plugins/docx-word-unlock/index.js 在 tools/pre-execute /
tools/post-execute 调用本脚本，JSON in / JSON out。等价于 Claude/Hermes 的
PreToolUse / PostToolUse 阶段。

处理策略（先温和后强硬，来源 2026-11-12 实测）：
  1. 探测：以 r+b 打开目标 .docx，PermissionError = 被占用（Word 以只读共享方式持有）；
  2. 归属：Restart Manager（Rstrtmgr.dll RmGetList）给出精确 PID；窗口标题含目标
     文件名作为第二证据（Word 标题形如「a.docx  -  兼容性模式 - Word」）；
  3. 温和：GetActiveObject("Word.Application") 只保存并关闭**目标文档**（用户未保存的
     改动先落盘），其他 Word 文档不受影响；
  4. 强硬：COM 够不着目标实例时（多实例时 ROT 只暴露一个，实测），只 taskkill
     **被归属到该文件的 WINWORD.EXE PID**——从不杀所有 Word 进程（同一时刻可能有
     用户正在编辑的其它 .docx，2026-11-12 实测实例上就有一个）；
  5. 释放后重新探测（最多 5s）；失败则如实记日志，不循环重试、不静默吞掉。

日志：<AI-Agent-Hub>/.hub/logs/docx-word-unlock.log（UTF-8，逐行追加）。

命令行自检：
  python hooks/docx_word_unlock.py --status  C:\\path\\a.docx   # 只查占用，不动进程
  python hooks/docx_word_unlock.py --release C:\\path\\a.docx   # 走一遍释放流程
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

try:  # Windows python 默认 GBK；hook 输入输出统一 UTF-8
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

HUB_ROOT = Path(r"C:\Users\yh109\Documents\GitHub\AI-Agent-Hub")
LOG_PATH = HUB_ROOT / ".hub" / "logs" / "docx-word-unlock.log"
PROBE_WAIT_SECONDS = 5.0
COM_TIMEOUT_SECONDS = 15

# ---------------------------------------------------------------- 文本解析

DOCX_TOKEN = re.compile(r'(?i)((?:[A-Za-z]:)?[^"\'<>\r\n|*?\s，。；：、（）]+\.docx)')
QUOTED_DOCX = re.compile(r'(?i)["\']([^"\']+\.docx)["\']')
# 写入意图：只有真写/替换/导出才算，纯读取（Document(p).paragraphs）不触发关 Word
WRITE_HINT = re.compile(
    r"(?i)(\.save\s*\(|\.saveas2?\s*\(|saveas\s*\(|os\.replace|os\.remove|os\.rename"
    r"|shutil\.(copy|copy2|move|replace)|Copy-Item|Move-Item|Set-Content|Out-File"
    r"|--convert-to|save_docx|save_pdf|ExportAsFixedFormat"
    r"|>\s*[^\s]*\.docx)"
)
PY_REF = re.compile(
    r"(?i)(?:^|[\s;&|])(?:python(?:\.exe)?|py)(?:\s+-X\s+utf8)?\s+"
    r"(?:\"([^\"]+\.py)\"|'([^']+\.py)'|([^\s\"']+\.py))"
)
PERMISSION_HINT = re.compile(
    r"(?i)(permissionerror|permission denied|拒绝访问|另一个程序|正在使用|being used by another"
    r"|sharing violation|errno 13|oserror.*\[13\]|文件正在使用)"
)
ENV_VAR = re.compile(r"\$env:([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
BATCH_VAR = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")


def expand_env_vars(text: str) -> str:
    """`$env:TEMP\\a.docx` / `%TEMP%\\a.docx` → 真实路径（agent 生成的命令常这么写）。"""
    if not text:
        return text
    text = ENV_VAR.sub(lambda m: os.environ.get(m.group(1), m.group(0)), text)
    return BATCH_VAR.sub(lambda m: os.environ.get(m.group(1), m.group(0)), text)


def collapse_slashes(text: str) -> str:
    """JSON/Python 源码里常见的 ``C:\\\\x\\\\a.docx`` → ``C:\\x\\a.docx``。"""
    return text.replace("\\\\", "\\")


def iter_docx_paths(text: str, cwd: str | None = None) -> list[str]:
    """从任意文本里取出可能存在的 .docx 绝对路径（保持顺序、去重）。"""
    if not text:
        return []
    out: list[str] = []
    seen: set[str] = set()

    def push(raw: str) -> None:
        raw = collapse_slashes(raw).strip().strip('"\'')
        if not raw:
            return
        if not os.path.isabs(raw):
            raw = os.path.join(cwd or os.getcwd(), raw)
        try:
            path = os.path.normpath(raw)
        except Exception:
            return
        key = os.path.normcase(path)
        if key in seen:
            return
        seen.add(key)
        out.append(path)

    for m in QUOTED_DOCX.finditer(text):
        push(m.group(1))
    # 引号内已经取过的路径，避免裸 token 再截出半截（含空格的路径只有引号形式可靠）
    masked = QUOTED_DOCX.sub(lambda m: " " * len(m.group(0)), text)
    for m in DOCX_TOKEN.finditer(masked):
        push(m.group(1))
    return out


def references_write(paths_in_text: str) -> bool:
    return bool(WRITE_HINT.search(paths_in_text or ""))


def collect_script_paths(command: str) -> list[str]:
    """命令里 `python xx.py` 引用的脚本（用于看脚本内部的 docx 目标）。"""
    found: list[str] = []
    for m in PY_REF.finditer(expand_env_vars(command or "")):
        raw = next((g for g in m.groups() if g), "")
        if not raw:
            continue
        candidate = collapse_slashes(raw.strip().strip('"\''))
        if not os.path.isabs(candidate):
            candidate = os.path.join(os.getcwd(), candidate)
        candidate = os.path.normpath(candidate)
        if os.path.isfile(candidate):
            found.append(candidate)
    return found


def read_script(path: str, limit: int = 512 * 1024) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except Exception:
        return ""


# ---------------------------------------------------------------- 占用探测

def is_locked(path: str) -> bool:
    """Word 打开 .docx 时以只读共享持有 → 任何 r+b 打开都是 PermissionError。"""
    try:
        with open(path, "r+b"):
            return False
    except PermissionError:
        return True
    except OSError as exc:
        return getattr(exc, "errno", None) in (13, 32)


def wait_unlocked(path: str, timeout: float = PROBE_WAIT_SECONDS) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_locked(path):
            return True
        time.sleep(0.1)
    return not is_locked(path)


# ------------------------------------------------------------ Restart Manager

class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _RM_UNIQUE_PROCESS(ctypes.Structure):
    _fields_ = [("dwProcessId", wintypes.DWORD), ("ProcessStartTime", _FILETIME)]


class _RM_PROCESS_INFO(ctypes.Structure):
    _fields_ = [
        ("Process", _RM_UNIQUE_PROCESS),
        ("strAppName", wintypes.WCHAR * 256),
        ("strServiceShortName", wintypes.WCHAR * 64),
        ("ApplicationType", ctypes.c_int),
        ("AppStatus", wintypes.ULONG),
        ("TSSessionId", wintypes.DWORD),
        ("bRestartable", wintypes.BOOL),
    ]


def restart_manager_holders(path: str) -> list[tuple[int, str]]:
    """Restart Manager 能正确报出占用 .docx 的 WINWORD PID（实测 2026-11-12）。"""
    try:
        rm = ctypes.WinDLL("Rstrtmgr.dll")
    except Exception:
        return []
    session = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(256)
    if rm.RmStartSession(ctypes.byref(session), 0, key) != 0:
        return []
    try:
        files = (wintypes.LPCWSTR * 1)(path)
        if rm.RmRegisterResources(session, 1, files, 0, None, 0, None) != 0:
            return []
        needed = wintypes.UINT(0)
        count = wintypes.UINT(16)
        arr = (_RM_PROCESS_INFO * 16)()
        reasons = wintypes.DWORD(0)
        code = rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), arr, ctypes.byref(reasons))
        if code not in (0, 234):  # 234 = ERROR_MORE_DATA（超过 16 个，取前 16 个足够）
            return []
        return [(int(arr[i].Process.dwProcessId), str(arr[i].strAppName)) for i in range(count.value)]
    except Exception:
        return []
    finally:
        try:
            rm.RmEndSession(session)
        except Exception:
            pass


# ------------------------------------------------------------ Word 进程与标题

def window_titles_by_pid() -> dict[int, list[str]]:
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    except Exception:
        return {}
    titles: dict[int, list[str]] = {}
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def on_window(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value:
                titles.setdefault(int(pid.value), []).append(buf.value)
        return True

    try:
        user32.EnumWindows(callback_type(on_window), 0)
    except Exception:
        return titles
    return titles


def winword_processes() -> list[dict]:
    try:
        import psutil
    except Exception:
        return []
    titles = window_titles_by_pid()
    rows: list[dict] = []
    for proc in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = proc.info
            if (info.get("name") or "").lower() != "winword.exe":
                continue
            rows.append({
                "pid": int(info["pid"]),
                "exe": info.get("exe") or "",
                "titles": titles.get(int(info["pid"]), []),
            })
        except Exception:
            continue
    return rows


def title_matches(path: str, titles: list[str]) -> bool:
    """Word 窗口标题以文档名开头（如「a.docx  -  兼容性模式 - Word」）。

    必须按开头匹配：`live_target.docx` 里含有 `target.docx`，用子串匹配会把
    另一个 Word 实例认成占用者并误杀（2026-11-12 实测踩到）。
    """
    base = os.path.basename(path).lower().strip()
    if not base:
        return False
    # 超长文件名 Word 会用省略号截断标题：只比较前缀，且要求前缀足够长
    probe_name = base if len(base) <= 40 else base[:30]
    for title in titles:
        head = title.strip().lower()
        if head == probe_name or head.startswith(probe_name + " ") or head.startswith(probe_name + "\u3000"):
            return True
        # 「name.docx - Word」也会出现无空格分隔的短标题
        if len(base) > 40 and head.startswith(probe_name):
            return True
    return False


def attribute(path: str) -> dict:
    """返回 {pids, evidence, procs, all_word_pids}。证据不足时 pids 为空。"""
    procs = winword_processes()
    by_pid = {p["pid"]: p for p in procs}
    pids: list[int] = []
    evidence: list[str] = []
    for pid, app in restart_manager_holders(path):
        if pid in by_pid and pid not in pids:
            pids.append(pid)
            evidence.append(f"Restart Manager:{app}")
    for proc in procs:
        if title_matches(path, proc["titles"]) and proc["pid"] not in pids:
            pids.append(proc["pid"])
            evidence.append("窗口标题匹配")
    return {
        "pids": pids,
        "evidence": evidence,
        "procs": procs,
        "all_word_pids": [p["pid"] for p in procs],
    }


# ------------------------------------------------------------ 温和路径（COM）

def _com_save_close(path: str) -> dict:
    """在子进程里跑：只保存并关闭目标文档，其它 Word 文档不动。"""
    try:
        import win32com.client as win32  # noqa: WPS433
    except Exception as exc:  # pywin32 缺失
        return {"action": "error", "detail": f"pywin32 不可用: {exc}"}
    try:
        app = win32.GetActiveObject("Word.Application")
    except Exception as exc:
        return {"action": "not_found", "detail": f"没有可用的 Word COM 实例: {exc}"}
    try:
        app.DisplayAlerts = 0
        target = os.path.normcase(os.path.normpath(path))
        for index in range(1, int(app.Documents.Count) + 1):
            doc = app.Documents.Item(index)
            try:
                full_name = os.path.normcase(os.path.normpath(str(doc.FullName)))
            except Exception:
                continue
            if full_name != target:
                continue
            saved = False
            try:
                doc.Save()  # 先把用户未保存的改动落盘
                saved = True
            except Exception:
                pass
            doc.Close(SaveChanges=0)
            return {"action": "closed", "saved": saved, "detail": "COM 保存并关闭目标文档"}
        return {"action": "not_found", "detail": "ROT 里的 Word 实例没有打开目标文档"}
    except Exception as exc:
        return {"action": "error", "detail": f"COM 关闭失败: {type(exc).__name__}: {exc}"}
    finally:
        try:
            app.DisplayAlerts = -1
        except Exception:
            pass


def com_save_close(path: str) -> dict:
    try:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.abspath(__file__), "--com-close", path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=COM_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        payload = (proc.stdout or "").strip().splitlines()
        for line in reversed(payload):
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except Exception:
                    continue
        return {"action": "error", "detail": f"COM 子进程无结果 rc={proc.returncode} {proc.stderr[:200]}"}
    except subprocess.TimeoutExpired:
        return {"action": "timeout", "detail": f"COM 关闭超时（{COM_TIMEOUT_SECONDS}s）"}
    except Exception as exc:
        return {"action": "error", "detail": f"COM 子进程失败: {exc}"}


# ---------------------------------------------------------------- 强制关闭

def kill_winword(pid: int) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = ((proc.stdout or "") + (proc.stderr or "")).strip()
        return proc.returncode == 0, output[:200]
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------- 释放流程

def release_lock(path: str, info: dict | None, log) -> dict:
    """按「COM 温和 → 归属 PID 强关 → 复探」释放锁。返回结果字典。"""
    result = {"path": path, "released": False, "method": "", "pid": None, "notes": []}
    attributed = info or attribute(path)
    pids = attributed.get("pids") or []
    all_word = attributed.get("all_word_pids") or []

    com = com_save_close(path)
    result["notes"].append(f"COM={com.get('action')}: {com.get('detail')}")
    if com.get("action") == "closed" and wait_unlocked(path):
        result.update(released=True, method="COM 保存并关闭目标文档")
        log(f"已关闭占用实例（方式：COM 保存并关闭目标文档）→ 锁已释放：{path}")
        return result

    if not pids:
        log(
            f"文件被占用但未能把占用者归属到 WINWORD.EXE（窗口标题 / Restart Manager 都没命中）；"
            f"当前 Word 进程 {all_word or '无'}，未关闭任何进程：{path}"
        )
        result["notes"].append("未找到可归属的 WINWORD PID，未关闭进程")
        return result

    for pid in pids:
        ok, detail = kill_winword(pid)
        result["notes"].append(f"taskkill {pid}: rc={'ok' if ok else 'fail'} {detail}")
        if wait_unlocked(path, timeout=3.0):
            result.update(released=True, method="关闭 WINWORD.EXE 进程", pid=pid)
            log(f"已关闭 PID {pid}（方式：taskkill WINWORD.EXE）→ 锁已释放：{path}")
            return result
        if not ok:
            log(f"taskkill PID {pid} 失败：{detail}")
    log(f"尝试关闭后文件仍被占用：{path}（进程 {pids}）")
    return result


# ---------------------------------------------------------------- 日志

def log_line(message: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"{stamp} {message}"
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, file=sys.stderr)
    except Exception:
        pass


# pre/post 跨进程配对：DSH 的 pre 事件拿不到 callId（2026-11-12 实测），
# 模块内 Map 又只活在 JS 进程里；把「刚释放过哪个文件、释放前 mtime/size」落到
# 状态文件，post 阶段据此判断写入是否真的发生。
STATE_PATH = HUB_ROOT / ".hub" / "logs" / "docx-word-unlock-state.json"
STATE_TTL_SECONDS = 300


def load_state() -> dict:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(state: dict) -> None:
    now = time.time()
    pruned = {
        key: value for key, value in state.items()
        if isinstance(value, dict) and now - float(value.get("ts") or 0) <= STATE_TTL_SECONDS
    }
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_PATH.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(pruned, fh, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except Exception:
        pass


# ---------------------------------------------------------------- 事件处理

def targets_from_tool_input(tool_name: str, tool_input: dict, cwd: str) -> list[str]:
    blob = expand_env_vars(json.dumps(tool_input or {}, ensure_ascii=False))
    targets = list(iter_docx_paths(blob, cwd=cwd))
    if re.search(r"(?i)(pwsh|bash|shell|terminal|command|exec)", tool_name or ""):
        command = ""
        if isinstance(tool_input, dict):
            command = str(tool_input.get("command") or tool_input.get("cmd") or tool_input.get("script") or "")
        for script in collect_script_paths(command):
            body = read_script(script)
            if ".docx" in body.lower():
                for candidate in iter_docx_paths(body, cwd=cwd):
                    if candidate not in targets:
                        targets.append(candidate)
                if references_write(body):
                    blob += "\n" + body
    return [p for p in targets if os.path.isfile(p)], blob


def handle_pre(payload: dict) -> dict:
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    cwd = str(payload.get("cwd") or os.getcwd())
    targets, blob = targets_from_tool_input(tool_name, tool_input, cwd)
    if not targets:
        return {}
    write_intent = references_write(blob) or bool(
        re.match(r"(?i)^(write|edit|multi_edit|str_replace_editor|apply_patch|patch|write_file)$", tool_name)
        and str(tool_input.get("file_path") or "").lower().endswith(".docx")
    )
    state = {"targets": [], "ts": time.time()}
    for path in targets:
        if not is_locked(path):
            state["targets"].append({"path": path, "locked": False})
            continue
        info = attribute(path)
        entry = {
            "path": path,
            "locked": True,
            "write_intent": write_intent,
            "pids": info["pids"],
            "evidence": info["evidence"],
            "all_word_pids": info["all_word_pids"],
            "mtime": os.path.getmtime(path),
            "size": os.path.getsize(path),
        }
        if not write_intent:
            log_line(f"检测到 .docx 被 Word 占用，但本次调用看不到写入意图，未关闭：{path}（Word 进程 {info['all_word_pids']}）")
            entry["skip"] = "no-write-intent"
            state["targets"].append(entry)
            continue
        for pid, evidence in zip(info["pids"] or [None], info["evidence"] or ["未归属"]):
            log_line(
                f"检测到 WINWORD.EXE 占用 PID {pid if pid is not None else '未知'}（目标：{path}；"
                f"证据：{evidence}；其它 Word 进程：{[p for p in info['all_word_pids'] if p != pid] or '无'}）"
            )
        released = release_lock(path, info, log_line)
        entry.update({
            "released": released["released"],
            "method": released["method"],
            "released_pid": released["pid"],
            "notes": released["notes"],
        })
        state["targets"].append(entry)
        if released["released"]:
            stored = load_state()
            stored[os.path.normcase(path)] = {
                "path": path,
                "mtime": entry["mtime"],
                "size": entry["size"],
                "method": released["method"],
                "tool": tool_name,
                "ts": time.time(),
            }
            save_state(stored)
    return {"state": state}


def handle_post(payload: dict) -> dict:
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    cwd = str(payload.get("cwd") or os.getcwd())
    result_text = str(payload.get("tool_result_text") or "")
    pre = payload.get("pre") or {}
    pre_targets = [t for t in (pre.get("targets") or []) if isinstance(t, dict)]
    pre_paths = [t.get("path") for t in pre_targets if t.get("path")]

    targets = list(dict.fromkeys(pre_paths + iter_docx_paths(expand_env_vars(result_text), cwd=cwd)))
    failed = bool(PERMISSION_HINT.search(result_text))
    if not targets and not failed:
        return {}

    released_now = []
    for path in targets:
        if not os.path.isfile(path):
            continue
        if failed and is_locked(path):
            info = attribute(path)
            log_line(f"写入失败（PermissionError/占用）→ 重新定位占用者：{path}")
            for pid, evidence in zip(info["pids"] or [None], info["evidence"] or ["未归属"]):
                log_line(f"检测到 WINWORD.EXE 占用 PID {pid if pid is not None else '未知'}（目标：{path}；证据：{evidence}）")
            outcome = release_lock(path, info, log_line)
            if outcome["released"]:
                released_now.append((path, outcome))

    if released_now:
        names = "、".join(p for p, _ in released_now)
        reason = (
            f"[docx-word-unlock] 写入失败原因是 Word 占用了 {names}；hook 已自动关闭占用它的 "
            f"WINWORD.EXE（只关归属到该文件的那一个实例）并确认锁已释放。"
            f"请原样重试刚才的写入操作，不要另存新文件。"
        )
        for path, outcome in released_now:
            log_line(f"链路：检测到 WINWORD.EXE 占用 → 已关闭（{outcome['method']}）→ 待重试写入：{path}")
        return {"action": "block", "reason": reason}

    # 成功路径：pre 阶段释放过锁的文件都记在状态文件里，写入后对比 mtime/size 就能判定
    # 是否真的写进原文件（不依赖 DSH 的 callId，pre 事件里拿不到它）。
    if not failed:
        arg_targets, _ = targets_from_tool_input(tool_name, tool_input, cwd)
        arg_keys = {os.path.normcase(p) for p in arg_targets}
        stored = load_state()
        consumed = []
        for key, entry in list(stored.items()):
            path = entry.get("path")
            if not path or not os.path.isfile(path):
                continue
            fresh = time.time() - float(entry.get("ts") or 0)
            if key not in arg_keys and not (not arg_keys and fresh < 60):
                continue
            try:
                now_mtime, now_size = os.path.getmtime(path), os.path.getsize(path)
            except OSError:
                continue
            changed = now_mtime != entry.get("mtime") or now_size != entry.get("size")
            if changed:
                log_line(f"链路：检测到 WINWORD.EXE 占用 → 已关闭 → 写入成功：{path}（tool={tool_name}）")
            else:
                log_line(f"链路：检测到 WINWORD.EXE 占用 → 已关闭 → 写入调用完成但文件 mtime/size 未变：{path}")
            consumed.append(key)
        if consumed:
            for key in consumed:
                stored.pop(key, None)
            save_state(stored)

    # 兼容：post 直接带了 pre 状态（同进程配对成功）时也按同样口径记一次
    write_targets = [
        entry for entry in pre_targets
        if entry.get("locked") and entry.get("write_intent") and not entry.get("skip")
    ]
    if write_targets and not failed:
        stored = load_state()
        for entry in write_targets:
            path = entry.get("path")
            if os.path.normcase(path) not in stored:
                continue
            try:
                now_mtime, now_size = os.path.getmtime(path), os.path.getsize(path)
            except OSError:
                continue
            if now_mtime != entry.get("mtime") or now_size != entry.get("size"):
                log_line(f"链路：检测到 WINWORD.EXE 占用 → 已关闭 → 写入成功：{path}（tool={tool_name}）")
                stored.pop(os.path.normcase(path), None)
        save_state(stored)
    return {}


# ---------------------------------------------------------------- 入口

def status(path: str) -> int:
    path = os.path.abspath(path)
    info = attribute(path) if os.path.isfile(path) else {"pids": [], "evidence": [], "all_word_pids": []}
    payload = {
        "path": path,
        "exists": os.path.isfile(path),
        "locked": is_locked(path) if os.path.isfile(path) else False,
        "holders": info.get("pids"),
        "evidence": info.get("evidence"),
        "word_processes": [
            {"pid": p["pid"], "titles": [t for t in p["titles"] if "word" in t.lower() or ".docx" in t.lower()]}
            for p in (info.get("procs") or [])
        ],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str]) -> int:
    if "--com-close" in argv:
        index = argv.index("--com-close")
        print(json.dumps(_com_save_close(argv[index + 1]), ensure_ascii=False))
        return 0
    if "--status" in argv:
        return status(argv[argv.index("--status") + 1])
    if "--release" in argv:
        path = os.path.abspath(argv[argv.index("--release") + 1])
        if not os.path.isfile(path):
            print(json.dumps({"error": f"not a file: {path}"}, ensure_ascii=False))
            return 2
        if not is_locked(path):
            print(json.dumps({"path": path, "locked": False, "released": True}, ensure_ascii=False))
            return 0
        info = attribute(path)
        result = release_lock(path, info, log_line)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["released"] else 1

    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except Exception:
        payload = {}
    event = str(payload.get("hook_event_name") or "")
    try:
        if event == "PreToolUse":
            out = handle_pre(payload)
        elif event == "PostToolUse":
            out = handle_post(payload)
        else:
            out = {}
    except Exception as exc:  # hook 永不让工具调用因自身异常失败
        log_line(f"hook 内部异常：{type(exc).__name__}: {exc}")
        out = {}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
