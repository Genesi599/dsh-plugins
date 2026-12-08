# -*- coding: utf-8 -*-
"""PreToolUse / UserPromptSubmit hook: 检测作图意图 → 强制注入 drawing_standards_checklist.md

触发条件(任一):
  - UserPromptSubmit:prompt 含作图、代谢组、细胞代谢偏好等关键词(中英)
  - PreToolUse Edit/Write/MultiEdit:file_path/path 在科研/作图项目内 + content/new_string 含作图关键词
  - PreToolUse Bash:command 含作图关键词、.py脚本或savefig
防抖:5 分钟窗口内同一 cwd 不重复注入(避免每个工具调用都注入浪费 token)。
注入方式:stdout JSON additionalContext(documented Claude Code hook API)→ Claude 看到 system reminder。
注意:本hook是提醒层;真正定稿必须由作图脚本显式运行 audit 并在不达标时 raise,不能把提醒当作验收结果。

Why: dispatch_preamble / preferences 一直说"作图必读 checklist",但 sub 容易忽略;hook 强制注入,
不依赖 LLM "记得读"。
"""
import json, sys, os, re, time
from pathlib import Path

from paths import MEMORY_DIR

try:  # hook stdin/stdout/stderr 强制 UTF-8(Windows python 默认 GBK,Claude Code 喂 UTF-8 会乱码)
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

CHECKLIST = MEMORY_DIR / 'drawing_standards_checklist.md'
LOCK_DIR = Path(os.environ.get('TEMP') or os.environ.get('TMP') or '/tmp')

DEBOUNCE_SEC = 120   # shorter window; dense plotting iterations still get a short nudge

ITERATION_RULE = """【作图快速迭代硬规则】
- 任何作图任务,在用户明确说满意 / 可以了 / 定稿 / 就用这个之前,都处于快速迭代模式。
- 快速迭代模式下:可以改脚本、重画预览、发 PNG/本地预览;不要写长期 memory,不要 commit,不要 push。
- 用户确认满意后,才补齐 sidecar、更新 memory、按规则逐文件 add + commit;push 只在用户要求或切机/交付需要时做。
"""

PLOTTED_DATA_RULE = """【读自己生成的图硬规则】
- 如果图是本机 / 本项目 / 当前对话自己生成或刚改过的,回答"图里有什么 / 能得到什么结论"时,先读同 stem 的 plotted-data CSV。
- 没有 CSV 就读 sidecar md + snapshot.py / 源脚本,必要时补生成 plotted dataframe;不要靠 PNG/SVG 识图来数边、读编号、判颜色。
- 只有外部来源且无数据文件的图片,才把视觉识别作为依据,并说明这是基于图像观察。
"""

ICON_RULE = """【图标库硬规则】
- 涉及物种 / 器官 / 组织图标、silhouette、icon 时,先查并复用 C:/Users/yh109/Documents/GitHub/python-drawing-yh/drawing_yh/icon/lib/ 或 drawing_yh.icon。
- 现有 PNG/SVG 能用就直接引用;缺图标时先补进 python-drawing-yh 图标库,不要在项目脚本里临时手画。
"""

DENSITY_RULE = """【作图密度硬规则】
- overlap=0 / outside=0 只是必要条件,不是紧凑版面合格终点。
- 8 pt 行列标签必须计算 rendered-bbox pitch_ratio;目标 1.4–1.9,>2.0 无合理理由不得定稿。
- marker_ratio=最大点径/行距默认 <=0.90;图高按上下边距 + 行数×row_pitch 计算,不要用过大固定 min_height。
- 同一数值单位共用一个 size scale / legend;出图日志必须报 overlap、outside、pitch_ratio、marker_ratio。
"""

LAYOUT_GATE_RULE = """【出图后定量门禁】
- 生成正式图前,作图脚本必须显式调用机械 `audit(fig, ...)`,不能只做视觉检查。
- audit 至少打印 `overlap/outside/pitch_ratio/marker_ratio`;无 marker 时明确写 `marker_ratio=N/A`。
- `overlap!=0`、`outside!=0`、8 pt 标签 `pitch_ratio` 不在 1.4–1.9,或 `marker_ratio>0.90` 时必须 raise/非零退出并继续改图。
- 没有新鲜通过的 audit 日志,不得回复“已完成/已验收/可定稿”,也不得把报告页加载成功当成版面验收成功。
"""

KEYWORDS = re.compile(
    r'(画图|作图|绘图|出图|figsize|配色|字号|panel|legend|colorbar|'
    # 自然迭代口语(2026-09-16 补: 之前只认显式"画图/作图", 用户说"这个图文字有重叠呀"命不中)
    r'画[一了下张个]|改图|改画|调图|重画|这张图|这个图|那张图|图(?:优化|重叠|紧凑|版面|排版|对齐|放大|缩小|很乱)|'
    r'虚线框|实线框|圈出|框出|'
    r'文字重叠|重叠|版面|排版|紧凑|留白|对齐|图例|刻度|轴标签|坐标轴|分面|堆叠|点图|柱状|条形|'
    r'热图|散点|小提琴|火山|箱线|气泡图|'
    r'生成.*(?:图|figure)|代谢组|细胞代谢|代谢偏好|metabolome|metabolic|plotting|figure|plot|'
    r'读图|看图|图中|图片.*结论|图.*结论|识图|plotted[-_ ]?data|sidecar|'
    r'图标|icon|silhouette|物种图标|器官图标|组织图标|'
    r'matplotlib|seaborn|drawing[_-]?yh|drawing_yh|'
    r'plt\.\w+|fig,\s*ax\s*=|savefig|heatmap|scatter|volcano|UMAP|tSNE|dotplot|feature_?plot|'
    r'scanpy\.pl|sc\.pl|subplots\(|FacetGrid|barplot|boxplot|violinplot)',
    re.IGNORECASE,
)

SCOPE_PATHS = [
    'python-drawing-yh', 'projects-yh',
    'D:/Projects', 'D:\\Projects',
    '/data/home/quj_lab/yanghang',
]


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    event = data.get('hook_event_name', '')
    text = ''
    in_scope = False

    if event == 'UserPromptSubmit':
        text = data.get('prompt', '')
        in_scope = True
    elif event == 'PreToolUse':
        tool_input = data.get('tool_input', {}) or {}
        file_path = str(tool_input.get('file_path') or tool_input.get('path') or '')
        content = str(
            tool_input.get('content', '')
            or tool_input.get('new_string', '')
            or tool_input.get('old_string', '')
        )
        command = str(tool_input.get('command', ''))
        text = file_path + '\n' + content + '\n' + command
        file_path_lower = file_path.lower().replace('\\', '/')
        in_scope = any(t.lower().replace('\\', '/') in file_path_lower for t in SCOPE_PATHS) or bool(command)
    else:
        sys.exit(0)

    if not in_scope or not text or not KEYWORDS.search(text):
        sys.exit(0)
    if not CHECKLIST.exists():
        sys.exit(0)

    lock = LOCK_DIR / '_drawing_hook_lock.txt'
    now = time.time()
    suppressed = False
    if lock.exists():
        try:
            if now - float(lock.read_text().strip()) < DEBOUNCE_SEC:
                suppressed = True
        except Exception:
            pass
    # On debounce window: emit a short nudge instead of full checklist (saves tokens
    # while still reminding — was the reason drawing steps sometimes got no reminder).
    if suppressed:
        out = {"hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": (
                "[drawing_standards_check] 仍在作图迭代(防抖窗口内，本次未重复粘贴完整清单)。"
                "落到正式图前必须遵循 drawing_standards_checklist.md：8pt 字锁死、figsize 反向适配、"
                "bbox/outside/marker_ratio 审计通过后才可定稿；自己生成的图先读 plotted-data CSV。"
            ),
        }}
        print(json.dumps(out, ensure_ascii=False))
        sys.exit(0)
    try:
        lock.write_text(str(now))
    except Exception:
        pass

    try:
        body = CHECKLIST.read_text(encoding='utf-8')
    except Exception:
        sys.exit(0)

    msg = (
        f"[drawing_standards_check] 检测到作图意图(事件={event}),强制粘 drawing_standards_checklist.md "
        f"({len(body)} chars)对照执行:\n\n"
        f"{ITERATION_RULE}\n"
        f"{PLOTTED_DATA_RULE}\n"
        f"{ICON_RULE}\n"
        f"{DENSITY_RULE}\n"
        f"{LAYOUT_GATE_RULE}\n"
        f"{body}\n\n"
        f"---\n"
        f"硬规则速记:① 优先复用 drawing-yh 现成模块(scatter/heatmap/venn/dotplot/chord 等),"
        f"不从零写 matplotlib ② 先快速迭代,用户满意前不写 memory/commit/push "
        f"③ 字体/figsize/配色/legend follow checklist ④ title/label 用英文 "
        f"⑤ 自己生成的图先读 plotted-data CSV,不要识图 ⑥ figure 归属 D:/Projects/<proj>/<module>/figure/ "
        f"⑦ 图标先用 drawing_yh.icon/lib,缺失再补库,不要临时手画 ⑧ 0重叠不等于紧凑,pitch_ratio 目标1.4–1.9、marker_ratio≤0.90 "
        f"⑨ 出图后回查 checklist"
    )

    out = {
        "hookSpecificOutput": {
            "hookEventName": event,
            "additionalContext": msg,
        }
    }
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()
