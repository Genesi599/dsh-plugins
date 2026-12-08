# -*- coding: utf-8 -*-
"""Server data provenance hook — 动物所服务器数据必须标清来源。

为什么：``/dellstorage0X/quj_lab/yanghang/`` 下面混着**自有测序数据**和**外源
下载数据**，没有统一标注时无法判断某块目录能不能删、删了会不会断掉别人或
自己还能复现的分析。2026-11-16 用户令：所有数据都要标清楚来源，区分自有
与外源，方便日后管理和清理。

本 hook 在两种时机注入同一套标注规范：

* ``UserPromptSubmit`` — 提示词涉及服务器数据（下载/清理/存放/迁移/来源）
* ``PreToolUse``      — 工具命令在 ``/dellstorage`` 上创建目录或拉取数据

另提供手动审计入口 ``python hooks/server_data_provenance_reminder.py --audit``
（走 ``ssh lab`` 扫描指定目录，列出缺标注的子目录）。
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from paths import MEMORY_DIR  # noqa: F401  (保持与其它 hook 相同的导入约定)

_DSH_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


LOCK_DIR = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp")
DEBOUNCE_SEC = 900

# 提示词触发：服务器 + 数据动作
PROMPT_KEYWORDS = re.compile(
    r"("
    r"服务器|集群|dellstorage|lab\s*(?:机|上|服务器)|"
    r"动物所.{0,6}(?:服务器|集群)|"
    r"数据.{0,6}(?:下载|清理|清理|存放|放哪|迁移|搬到|挪到|来源|出处|来源标注)|"
    r"(?:下载|清理|存放|迁移|搬迁).{0,8}数据|"
    r"(?:公共|外源|外部).{0,6}数据|"
    r"能不能删|可以删|删掉|清掉"
    r")",
    re.IGNORECASE,
)

# 工具触发：命令里出现 dellstorage 且是「建目录 / 拉数据 / 搬运」
STORAGE = re.compile(r"/dellstorage\d\d|ssh\s+lab\b", re.IGNORECASE)
DATA_OP = re.compile(
    r"("
    r"\bmkdir\b|\bwget\b|\bcurl\b|\baria2c\b|\brsync\b|\blftp\b|\bsftp\b|"
    r"\bgit\s+clone\b|\bunzip\b|\btar\s+-?x|"
    r"\bcp\s+-?[a-zA-Z]*\s|\bmv\s|\bln\s+-?s"
    r")",
    re.IGNORECASE,
)

CONVENTION = """[server_data_provenance] 动物所服务器数据必须标清来源（自有 vs 外源）——没有标注就无法判断能否清理。

规范：`/dellstorage0X/quj_lab/yanghang/<project>/` 下每条数据都要落在下面三类之一。

1) 外源下载 → `external/<ACCESSION>_<短名>/`，目录内必须有 `SOURCE.txt`：
     accession: GSE322831
     url:       https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE322831
     doi:       10.64898/2026.01.04.697548
     citation:  Joisher et al. 2026 bioRxiv
     downloaded: 2026-11-16
     size:      908 MB
     can_delete: yes|no   ← 分析做完后能否删，写清楚理由

2) 自有数据 → `own/<批次号或测序项目号>/`，目录内必须有 `BATCH.txt`：
     project_id: XS01KF2025020257 / PM-XS01KF2025020257-65
     vendor:     安诺优达 / 诺禾 / 华大
     delivered:  2026-01-26
     contact:    送样人
     raw_keep:   yes|no   ← RAW FASTQ/BAM 是否长期保留
     can_delete: yes|no

3) 分析产物 → `derived/`，每个结果目录写 `DERIVED.txt`：
     inputs:  由哪个 own/ 或 external/ 目录算出来（相对路径）
     script:  生成脚本路径
     can_delete: yes（可从 inputs 重算）| no

4) 项目根目录必须有 `_PROVENANCE.md`，一行一个子目录：
     <子目录>\t<own|external|derived>\t<来源ID>\t<大小>\t<can_delete>

自检（建目录后立刻跑一次）：
  ssh lab 'cd <项目目录> && for d in */; do \
    [ -f "$d/SOURCE.txt" ] || [ -f "$d/BATCH.txt" ] || [ -f "$d/DERIVED.txt" ] \
      || echo "缺来源标注: $d"; done'

顺序：**先建标注文件，再往里放数据**。账号下其它人的目录（quj_lab/<别人>/）不写标注，只在 `_PROVENANCE.md` 记一行 `external/<owner>`。"""

NEW_DIR_NOTE = """[server_data_provenance] 正在服务器上新建目录或拉取数据。

放数据之前先把标注文件建好：
* 外源（GEO/PRIDE/Zenodo/GWAS …）→ `external/<ACCESSION>_<短名>/SOURCE.txt`
  必填：accession / url / doi / citation / downloaded / size / can_delete
* 自有（测序交付）→ `own/<批次号>/BATCH.txt`
  必填：project_id / vendor / delivered / contact / raw_keep / can_delete
* 分析产物 → `derived/<结果名>/DERIVED.txt`
  必填：inputs（由哪个目录算出）/ script / can_delete

并同步项目根 `_PROVENANCE.md` 一行。没有来源标注的数据块，日后无法判断能否清理。"""


def prompt_text(data: dict) -> str:
    return str(data.get("prompt") or data.get("user_message") or "")


def tool_text(tool_input: dict) -> str:
    return "\n".join(
        str(tool_input.get(key, ""))
        for key in ("command", "cmd", "new_string", "content")
    )


def debounced(tag: str = "generic") -> bool:
    lock = LOCK_DIR / f"_server_data_provenance_{tag}.txt"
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


def emit(event: str, message: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": message,
        }
    }, ensure_ascii=False))


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return
    event = data.get("hook_event_name", "")

    if event == "UserPromptSubmit":
        text = prompt_text(data)
        if not text or not PROMPT_KEYWORDS.search(text):
            return
        if debounced("prompt"):
            return
        emit(event, CONVENTION)
        return

    if event == "PreToolUse":
        text = tool_text(data.get("tool_input", {}) or {})
        if not text or not STORAGE.search(text) or not DATA_OP.search(text):
            return
        # 建目录 / 拉数据时给「先建标注」的短提醒；同一条命令不重复灌输全文
        if debounced("tool"):
            return
        emit(event, NEW_DIR_NOTE)
        return


# ---------------------------------------------------------------------------
# 手动审计：python hooks/server_data_provenance_reminder.py --audit [目录...]
# ---------------------------------------------------------------------------
def audit(paths=None) -> int:
    paths = paths or ["/dellstorage09/quj_lab/yanghang",
                      "/dellstorage08/quj_lab/yanghang"]
    script = r"""
for root in "$@"; do
  [ -d "$root" ] || continue
  echo "=== $root ==="
  n_ok=0; n_bad=0
  for d in "$root"/*/; do
    [ -d "$d" ] || continue
    if [ -f "$d/SOURCE.txt" ] || [ -f "$d/BATCH.txt" ] || [ -f "${d}DERIVED.txt" ] \
       || [ -f "${d}_PROVENANCE.md" ] || [ -f "${d}PROVENANCE.md" ]; then
      n_ok=$((n_ok+1))
    else
      n_bad=$((n_bad+1)); echo "  缺标注: $d"
    fi
  done
  echo "  --- 有标注 $n_ok / 缺标注 $n_bad"
done
"""
    try:
        # 注意：不能用 text=True —— Windows 文本模式会把 "\n" 翻成 "\r\n"，
        # 远端 bash 收到 CR 会报 `$'\r': command not found`。按字节发。
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
             "lab", "bash -s -- " + " ".join(paths)],
            input=script.encode("utf-8"), capture_output=True,
            timeout=120, check=False,
            creationflags=_DSH_NO_WINDOW,
        )
    except Exception as exc:                            # noqa: BLE001
        print(f"审计失败: {exc}")
        return 2
    out = (r.stdout or b"").decode("utf-8", "replace")
    err = (r.stderr or b"").decode("utf-8", "replace")
    if r.returncode:
        print(f"审计失败 (exit {r.returncode}): "
              f"{(err or out).strip()[:300]}")
        return 2
    print(out.rstrip())
    return 0


if __name__ == "__main__":
    if "--audit" in sys.argv:
        extra = [a for a in sys.argv[1:] if not a.startswith("--")]
        raise SystemExit(audit(extra or None))
    main()