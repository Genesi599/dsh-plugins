#!/usr/bin/env python3
"""dsh_autosync.py — home→lab 单向自动同步 hook（2026-11-08 DSH工程师）

设计（用户令：家里电脑对 DSH 的改动要始终同步到实验室电脑；lab 为主、home 可能不开机）：
  * 机器判定：~/.dsh/relay.json 的 machineId（home / lab）
  * home 侧（副机，写）：把「DSH 改动」落成 git 提交并 push 到 origin
      范围（白名单）：dsh/ 、hooks/ 、skills/ 、memory/ 的新增+修改；.hub/ 只同步已跟踪文件的修改
      另做 profile 镜像：~/.dsh/profiles/desktop/cordis.patch.yml → dsh/profile-mirror/home/cordis.patch.yml
      不做：.gitignore 覆盖的机器私有 runtime、任何凭据（*.credentials* 等已在 .gitignore）、force push
  * lab 侧（主机，读）：fetch 后若落后且工作区干净 → `merge --ff-only`；不干净或分叉 → 只记日志不动作
  * 安全：节流（默认 300s）、静默窗（范围内文件 45s 内有改动则跳过）、永不 force、永不 rebase 冲突硬解、
    任何异常只写日志并 exit 0（绝不能打断 DSH 回合）

用法：
  python hooks/dsh_autosync.py --trigger timer|startup|manual [--force] [--dry-run] [--why "文本"]
输出：无 stdout 依赖；日志 ~/.dsh/notes/autosync.log，状态 ~/.dsh/notes/autosync.state.json
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
_DSH_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # 2026-11-12: 子进程不弹控制台窗口

REPO = Path(os.environ.get("DSH_AUTOSYNC_REPO") or Path(__file__).resolve().parent.parent)
HOME = Path(os.path.expanduser("~"))
DSH_HOME = Path(os.environ.get("DSH_HOME") or (HOME / ".dsh"))
LOG = DSH_HOME / "notes" / "autosync.log"
STATE = DSH_HOME / "notes" / "autosync.state.json"

THROTTLE_SEC = 300
QUIET_SEC = 120
MAX_LOG_BYTES = 512 * 1024
GIT_TIMEOUT = 90

# 需要同步的路径（相对仓库根）
SYNC_TRACKED = ["dsh", "hooks", "skills", "memory", ".hub"]   # git add -u（只动已跟踪文件）
SYNC_NEW_DIRS = ["dsh", "hooks", "skills", "memory"]          # 允许纳入新文件
# 显式拒绝清单（2026-11-08 Yat2 口径收紧）：黑板与任务表由管理者手工推，
# 自动提交会把半截状态推上去、且易与多人编辑打架 → 一律不自动同步。
DENY_RE = re.compile(r"^(\.hub/projects/[^/]+/(board\.md|tasks\.json))$")
COMMIT_LIST_CAP = 200
PROFILE_SRC = DSH_HOME / "profiles" / "desktop" / "cordis.patch.yml"
PROFILE_DST = REPO / "dsh" / "profile-mirror" / "home" / "cordis.patch.yml"


# ---------- 基础设施 ----------
def log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        if LOG.exists() and LOG.stat().st_size > MAX_LOG_BYTES:
            shutil.move(str(LOG), str(LOG) + ".1")
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
    except Exception:
        pass


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(**kw) -> None:
    try:
        st = read_state()
        st.update(kw)
        st["updatedAt"] = int(time.time())
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def machine_id() -> str:
    try:
        cfg = json.loads((DSH_HOME / "relay.json").read_text(encoding="utf-8"))
        mid = str(cfg.get("machineId") or "").strip().lower()
        if mid in ("home", "lab"):
            return mid
    except Exception:
        pass
    return "home" if "yh599" in str(HOME).lower() else "lab"


def git(*args: str) -> subprocess.CompletedProcess:
    # core.quotepath=false：保证非 ASCII 路径原样输出（否则中文文件名会被引号+八进制转义，后续 pathspec 匹配不上）
    return subprocess.run(
        ["git", "-c", "core.quotepath=false", *args], cwd=str(REPO), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    
        creationflags=_DSH_NO_WINDOW,
    )


def branch() -> str:
    r = git("symbolic-ref", "--short", "HEAD")
    return (r.stdout or "").strip() or "main"


def in_progress_operation() -> str | None:
    """仓库处于 rebase/merge/cherry-pick/revert 中间态 → 返回操作名（此轮必须跳过）。

    理由（2026-11-08 应用开发 · DSH工程师 提出）：autosync 若在 rebase 中途执行 add/commit
    会污染 rebase 索引。跳过一轮零成本。
    """
    probes = (
        ("rebase-merge", "rebase"),
        ("rebase-apply", "rebase"),
        ("MERGE_HEAD", "merge"),
        ("CHERRY_PICK_HEAD", "cherry-pick"),
        ("REVERT_HEAD", "revert"),
    )
    for probe, label in probes:
        try:
            r = git("rev-parse", "--git-path", probe)
            raw = (r.stdout or "").strip()
            if not raw:
                continue
            path = Path(raw)
            if not path.is_absolute():
                path = REPO / path
            if path.exists():
                return label
        except Exception:
            continue
    return None


# ---------- home 侧 ----------
def mirror_profile() -> str | None:
    """把 home 的 profile patch 镜像进仓库（只当内容变化时）。"""
    if not PROFILE_SRC.exists():
        return None
    try:
        src = PROFILE_SRC.read_text(encoding="utf-8")
    except Exception as e:
        log(f"mirror: 读 profile 失败 {e}")
        return None
    header = (
        "# ⚠️ 自动镜像文件，勿手改本体（源头 = home 机 ~/.dsh/profiles/desktop/cordis.patch.yml）\n"
        "# 由 hooks/dsh_autosync.py 生成；用于让 lab 侧看到 home 的 DSH 配置漂移（不自动应用到 lab）。\n"
        f"# mirrored_at(UTC) = {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n"
    )
    body = header + src
    try:
        if PROFILE_DST.exists() and PROFILE_DST.read_text(encoding="utf-8") == body:
            return None
        PROFILE_DST.parent.mkdir(parents=True, exist_ok=True)
        PROFILE_DST.write_text(body, encoding="utf-8")
        return str(PROFILE_DST.relative_to(REPO))
    except Exception as e:
        log(f"mirror: 写镜像失败 {e}")
        return None


def scope_is_quiet() -> bool:
    """范围内文件 45s 内有改动 → 视为还在写，跳过（避免提交半成品）。"""
    now = time.time()
    for top in SYNC_NEW_DIRS + [".hub"]:
        root = REPO / top
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in (".git", "node_modules", "__pycache__")]
            for fn in filenames:
                if fn == ".routing-shadow.json":
                    continue
                try:
                    if now - (Path(dirpath) / fn).stat().st_mtime < QUIET_SEC:
                        return False
                except Exception:
                    continue
    return True


def resync_stale_files(br: str) -> list[str]:
    """home 落后远端时，把「本地只是旧状态」的文件对齐到远端版本。

    背景（2026-11-15 实测）：home 落后 10 个提交时，工作区里仍是旧内容。原流程是
    `git add -u` → commit → `pull --rebase`，于是旧内容被当成真实改动提交，rebase 与远端
    同文件同位置冲突 → `rebase --abort` → 永远推不上去（不覆盖远端，但 home 就此卡住，
    要人工介入）。

    这里在 add **之前**做三方比对，只收拾「假改动」：
        本地内容 == 本地 HEAD（home 没真改它）  且  远端 != 本地 HEAD（远端确有新版本）
        → 判定为旧状态残留，直接写入远端版本。
    真改过的文件（本地 != HEAD）一律不碰，仍交给 rebase 按正常流程合并/报冲突。
    行尾 CRLF/LF 归一化后比较，避免格式差异被误判成改动。
    """
    git("fetch", "origin", br)
    behind = (git("rev-list", "--count", f"HEAD..origin/{br}").stdout or "0").strip()
    if behind in ("0", ""):
        return []
    remote_changed = [f.strip() for f in (git("diff", "--name-only", f"HEAD..origin/{br}").stdout or "").split("\n") if f.strip()]
    scope = tuple(SYNC_TRACKED + SYNC_NEW_DIRS + [".hub"])

    def norm(s: str) -> str:
        return s.replace("\r\n", "\n")

    fixed: list[str] = []
    for f in remote_changed:
        path = REPO / f
        if not path.is_file():
            continue
        if not f.startswith(tuple(p + "/" for p in scope)):
            continue
        head_r = git("show", f"HEAD:{f}")
        remote_r = git("show", f"origin/{br}:{f}")
        if head_r.returncode != 0 or remote_r.returncode != 0:
            continue                        # 新增/删除文件不在此处理范围
        try:
            local_text = path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if norm(local_text) == norm(head_r.stdout) and norm(remote_r.stdout) != norm(head_r.stdout):
            try:
                path.write_text(remote_r.stdout, encoding="utf-8", newline="")
                fixed.append(f)
            except Exception:
                continue
    return fixed


def home_push(force: bool, dry_run: bool) -> dict:
    res = {"machine": "home", "action": "push", "committed": None, "pushed": False}
    st = read_state()
    last = int(st.get("lastHomePushAt") or 0)
    if not force and time.time() - last < THROTTLE_SEC:
        res["skipped"] = f"throttle({THROTTLE_SEC}s)"
        return res
    op = in_progress_operation()
    if op:
        res["skipped"] = f"git-{op}-in-progress"
        return res
    if not force and not scope_is_quiet():
        res["skipped"] = f"quiet-window({QUIET_SEC}s)"
        return res

    mirrored = mirror_profile()
    if mirrored:
        res["mirrored"] = mirrored

    if dry_run:
        porcelain = git("status", "--porcelain", "--", *SYNC_TRACKED, *SYNC_NEW_DIRS)
        res["dryRunPorcelain"] = (porcelain.stdout or "").strip().splitlines()[:20]
        return res

    # 0) 落后远端时先对齐「假改动」：旧状态残留不该被当成 home 的改动提交
    #    （2026-11-15：home 落后时会把旧版本内容 commit，rebase 冲突 abort → 永远推不上）
    if not dry_run:
        resynced = resync_stale_files(branch())
        if resynced:
            res["resynced"] = resynced[:20]
            log(f"home: {len(resynced)} 个文件本地是旧状态残留，已对齐远端（不产生假改动）: {resynced[:8]}")

    # 1) 暂存：已跟踪文件的修改/删除 + 白名单目录内新文件
    #    按「实际存在的目录」分批传 pathspec——任一不存在会让整条 git add 失败（临时仓库/新环境更稳）
    tracked = [p for p in SYNC_TRACKED if (REPO / p).exists()]
    if tracked:
        git("add", "-u", "--", *tracked)
    newdirs = [p for p in SYNC_NEW_DIRS if (REPO / p).exists()]
    if newdirs:
        git("add", "--", *newdirs)
    staged = (git("diff", "--cached", "--name-only").stdout or "").strip()
    if not staged:
        write_state(lastHomePushAt=int(time.time()))
        res["skipped"] = "no-changes"
        return res

    files = staged.splitlines()

    # 2) 口径拒绝清单（2026-11-08 Yat2）：board.md / tasks.json 由管理者手工推，不自动同步
    denied = [f for f in files if DENY_RE.match(f)]
    if denied:
        git("reset", "-q", "--", *denied)
        log(f"home: 按口径剔除（board/tasks 由管理者手工推）: {denied[:8]}")
        files = [f for f in files if f not in denied]

    # 3) 越界守卫：只提交白名单前缀内文件（防止把别处改动带进来）
    allowed_prefix = tuple(f"{d}/" for d in (SYNC_NEW_DIRS + [".hub"]))
    out_of_scope = [f for f in files if not f.startswith(allowed_prefix)]
    if out_of_scope:
        log(f"home: 暂存区含范围外文件，撤回暂存: {out_of_scope[:8]}")
        git("reset", "-q", "--", *out_of_scope)
        files = [f for f in files if f not in out_of_scope]
    if not files:
        res["skipped"] = "only-out-of-scope"
        res["denied"] = denied[:20]
        return res

    br = branch()
    listed = files[:COMMIT_LIST_CAP]
    body = "\n".join(f"- {f}" for f in listed)
    if len(files) > COMMIT_LIST_CAP:
        body += f"\n… 其余 {len(files) - COMMIT_LIST_CAP} 项省略"
    msg = f"autosync(home): {len(files)} 项 DSH 改动\n\n文件清单：\n{body}"
    c = git("commit", "-q", "-m", msg)
    if c.returncode != 0:
        log(f"home: commit 失败 {c.stderr.strip()[:300]}")
        res["error"] = "commit-failed"
        return res
    res["committed"] = (git("rev-parse", "--short", "HEAD").stdout or "").strip()

    # 3) 先同步远端（rebase 冲突就放弃本次推送，不硬解）
    #    rebase.autostash=true：本机工作区常有别线未提交 WIP，不带 autostash 时 pull --rebase 会
    #    直接报 "You have unstaged changes" → 永远推不上去（2026-11-08 实测）。autostash 只在需要时
    #    暂存并在 rebase 后恢复；若恢复冲突则 rebase 失败 → 走下面的 abort 并记日志（不硬解、可人工恢复 stash）
    git("fetch", "origin", br)
    behind = git("rev-list", "--count", f"HEAD..origin/{br}")
    if (behind.stdout or "0").strip() not in ("0", ""):
        rb = git("-c", "rebase.autostash=true", "pull", "--rebase", "origin", br)
        if rb.returncode != 0:
            git("rebase", "--abort")
            log(f"home: rebase 失败，跳过推送（可能 autostash 恢复冲突，stash 可用 git stash list 查）: {rb.stderr.strip()[:300]}")
            res["error"] = "rebase-conflict"
            return res

    p = git("push", "origin", f"HEAD:{br}")
    if p.returncode == 0:
        res["pushed"] = True
        write_state(lastHomePushAt=int(time.time()), lastHomeCommit=res["committed"])
        log(f"home: pushed {res['committed']} ({len(files)} files) → origin/{br}")
    else:
        log(f"home: push 失败: {(p.stderr or p.stdout).strip()[:300]}")
        res["error"] = "push-failed"
    return res


# ---------- lab 侧 ----------
def lab_pull(force: bool, dry_run: bool) -> dict:
    res = {"machine": "lab", "action": "pull", "pulled": False}
    st = read_state()
    last = int(st.get("lastLabPullAt") or 0)
    if not force and time.time() - last < THROTTLE_SEC:
        res["skipped"] = f"throttle({THROTTLE_SEC}s)"
        return res
    op = in_progress_operation()
    if op:
        res["skipped"] = f"git-{op}-in-progress"
        return res

    br = branch()
    git("fetch", "origin", br)
    behind = (git("rev-list", "--count", f"HEAD..origin/{br}").stdout or "0").strip()
    res["behind"] = behind
    if behind in ("0", ""):
        write_state(lastLabPullAt=int(time.time()))
        res["skipped"] = "up-to-date"
        return res

    dirty = (git("status", "--porcelain", "--untracked-files=no").stdout or "").strip()
    if dirty:
        res["trackedChanges"] = len(dirty.splitlines())
    if dry_run:
        res["dryRun"] = f"would-ff-merge {behind} commits (trackedChanges={len(dirty.splitlines()) if dirty else 0})"
        return res

    # 直接尝试 ff-only 合并：git 自己最清楚会不会被本地改动/untracked 碰撞挡住。
    # 口径（2026-11-08 信使提出、本线采纳）：**untracked 不算脏**——ff-merge 只改已跟踪文件，
    # untracked 不影响合并；只有「会覆盖 untracked」等极端碰撞时 git 自己拒绝，落在下面的 error 分支。
    m = git("merge", "--ff-only", f"origin/{br}")
    if m.returncode == 0:
        res["pulled"] = True
        res["head"] = (git("rev-parse", "--short", "HEAD").stdout or "").strip()
        write_state(lastLabPullAt=int(time.time()), lastLabHead=res["head"])
        log(f"lab: ff-merged {behind} commits → {res['head']}")
    else:
        err = (m.stderr or m.stdout or "").strip()
        low = err.lower()
        if "would be overwritten" in low or "local changes" in low or "not possible because you have unmerged" in low:
            res["skipped"] = "tracked-changes-block-merge"
            log(f"lab: 已跟踪文件本地改动挡住 ff-merge（untracked 已按口径忽略）: {err[:240]}")
        else:
            res["error"] = "ff-merge-failed"
            log(f"lab: ff-only 合并失败: {err[:240]}")
        write_state(lastLabPullAt=int(time.time()))
    return res


# ---------- 入口 ----------
def main(argv: list[str]) -> int:
    trigger = "manual"
    force = False
    dry_run = False
    if "--trigger" in argv:
        i = argv.index("--trigger")
        if i + 1 < len(argv):
            trigger = argv[i + 1]
    # 只有人工手动触发才绕过节流/静默窗；startup/timer 都必须走守卫（防提交别线 WIP）
    force = "--force" in argv or trigger == "manual"
    dry_run = "--dry-run" in argv or "--dry-run" in argv
    # 总开关（回退用）：DSH_AUTOSYNC=0 → 什么都不做
    if str(os.environ.get("DSH_AUTOSYNC", "1")).strip() == "0":
        print(json.dumps({"skipped": "disabled-by-env(DSH_AUTOSYNC=0)"}, ensure_ascii=False))
        return 0
    try:
        mid = machine_id()
        t0 = time.time()
        if mid == "home":
            res = home_push(force=force, dry_run=dry_run)
        else:
            res = lab_pull(force=force, dry_run=dry_run)
        res["trigger"] = trigger
        res["ms"] = int((time.time() - t0) * 1000)
        if not dry_run:
            now = int(time.time())
            write_state(lastRunAt=now, lastTickAt=now, lastTickMachine=mid,
                        lastRunTrigger=trigger, lastResult=res)
            # heartbeat：每 tick 必落一行（含 up-to-date/throttle/quiet 等空转），
            # 便于区分「timer 空转正常」与「spawn 失败/插件没起来」（2026-11-08 信使建议）
            log("heartbeat machine={mid} trigger={tg} action={ac} skipped={sk} committed={cm} pushed={pu} behind={bh} error={er}".format(
                mid=mid, tg=trigger, ac=res.get("action", "-"), sk=res.get("skipped") or "-",
                cm=res.get("committed") or "-", pu=res.get("pushed"), bh=res.get("behind", "-"),
                er=res.get("error") or "-"))
        print(json.dumps(res, ensure_ascii=False))
        if res.get("error"):
            log(f"结果（{mid}）: {json.dumps(res, ensure_ascii=False)}")
    except Exception as e:  # 绝不抛
        log(f"异常: {type(e).__name__}: {e}")
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
