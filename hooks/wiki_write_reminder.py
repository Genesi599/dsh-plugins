# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：写 wiki（TiddlyWiki/yhtiddly）时，按**身分**分流。

⛔ 职责边界（2026-11-25 杨航令，最高优先）
  写 wiki 是**维基管家**的职责，不是任何 agent 的默认职责。
  所以本 hook 分两路：
    · 调用方是维基管家（session id 在 scripts/wiki_writers.json 白名单里）
      → 注入完整写作规范（gate / created / modified / 引用 / tag / KaTeX …）。
    · 调用方不是维基管家
      → **只注入「交给维基管家」的指令，不注入任何写作规范**
        （不教怎么写 = 机械上不鼓励越界写）。
  判定依据：环境变量 DSH_SESSION_ID；白名单文件缺失或不可读时**保守走非管家分支**。

  Why（2026-11-25 事故）：PrimCell 建模师被要求「把策展写到 wiki」，
  直接自己跑了 gate 并准备写条目，被杨航令纠正
  「写wiki不是你的工作，为啥不让维基管家写」。
  旧版本这个 hook 对**所有** agent 都注入完整写作规范 ——
  等于在教每个 agent 怎么写 wiki，这就是越界的直接诱因。

failure-open：解析失败、非匹配事件、非写入意图均不注入。
"""
from __future__ import annotations

import json
import os
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WRITERS = os.path.join(ROOT, "scripts", "wiki_writers.json")

WIKI = r"(?:wiki|Wiki|TiddlyWiki|tiddlywiki|yhtiddly|知识库|条目|tiddler|知识条目|概念条目|笔记库)"
WRITE = (
    r"(?:写|加|建|创建|更新|完善|补|记录|存|消化|放进|改成|做成|录入|导入|import|create|update|add|write|save|ingest)"
)
TRIGGER = re.compile(
    rf"(?:{WRITE}.{{0,30}}{WIKI}|{WIKI}.{{0,30}}{WRITE}|"
    rf"做成条目|做条目|写成条目|建条目|存进(?:wiki|知识库)|加到(?:wiki|知识库)|写进(?:wiki|知识库)|"
    rf"完善(?:wiki|知识库|条目)|补(?:充|齐).{{0,10}}(?:条目|引用|wikilink))",
    re.IGNORECASE,
)

ROUTING = (
    "【⛔ 职责边界 · 2026-11-25 杨航令｜写 wiki 不归你】\n"
    "写 wiki 是**维基管家**的职责。本会话不是维基管家，"
    "**不要自己跑 `wiki_memory_gate.py`、不要自己 PUT 任何 tiddler**。\n"
    "\n**正确动作（三选一，按项目找对应线）：**\n"
    "1) 用 `agent_message`（或经管理者 `taskline_prompt`）把内容交给本项目的「维基管家」线；\n"
    "2) 交接稿必须写全，让对方不用回头问你：**建议标题 / 正文全文 / tags（多词 tag 用双方括号）/ "
    "正文里要链的库内已有条目清单 / 引用（Zotero BBT citation key；**无 hub 就当场建**，禁止「hub 待建」占位）**；\n"
    "3) 若这条知识本来就不该进 wiki（属项目侧文档、脚本、踩坑），**不要转交**，留在项目 memory / commit message 里。\n"
    "\n**为什么**：2026-11-25 PrimCell 建模师被要求「把策展写到 wiki」时自己动手写，被杨航令纠正。"
    "职责混着干会让 wiki 的格式/引用/tag 规范失去单一责任人。\n"
    "**边界提示**：交付说明里写「已转交维基管家（session/线名）」即可，不要替它宣称已写完。"
)

MSG = (
    "【写 wiki 前置闸门 · 用户令 2026-11-12】这条请求涉及向 TiddlyWiki/yhtiddly 知识库写入内容。\n"
    "**第一步先跑这一条**（真读必读记忆并打印硬规则摘要，随后本会话才允许写）：\n"
    "`python scripts/wiki_memory_gate.py --read`\n"
    "`wiki_publish.py` 的 preflight / put / publish / relink 在无有效 token 时**直接 exit 3 拒绝写入**；"
    "记忆文件被改动过 token 即失效，需重读。\n"
    "**0) ⛔ 硬规则（第一优先，2026-11-12 用户令）：未读到正文全文，不得新建 paper hub。**\n"
    "   —— 只有摘要 / 补充材料 / 二手介绍时，hub 里不得出现机制结论；摘要内容只能标「摘要所述」并写清信息边界。\n"
    "   —— 机械闸门已生效：`wiki_publish.py publish/put` 对 tags 含 `paper` 的**新建**条目，缺 `--fulltext-read` 直接 exit 4 拒绝。\n"
    "   —— 合规做法三选一：① 先拿到正文 PDF 通读后建；② 急用先建 alias-stub（`--tags alias-stub`，正文只写一行重定向）；③ 确已通读则加 `--fulltext-read` 显式声明。\n"
    "   —— Why：2026-11-12 Zhou 2026 事故——只有 mmc1 补充材料就写了机制 hub，被用户当场问「你看过正文吗就写 hub」。\n"
    "**0b) 两条写作禁忌（2026-11-12 用户令，长期偏好）：**\n"
    "   —— 不写本地路径：wiki 里不出现 `D:\\Projects\\...` / `C:\\Users\\...`；指代数据写「本项目自有分析（日期）」或数据本身。\n"
    "   —— 不单独列「关联条目 / 相关」关键词清单：条目末尾不要排 `[[A]] · [[B]] · [[C]]`；关联靠正文里自然出现的链接。\n"
    "   —— 自检：发布后该条目 grep 无盘符路径、无 `!!! 关联`/`!!! 相关` 节。\n"
    "   —— 论文 hub 只写论文（内容边界，2026-11-12 杨航定）：判据 = 「这句话 5 年后对『读这篇论文的人』是否仍有用」。\n"
    "      · 进 hub：论文做了什么、作者结论、方法要点、作者自述局限、（必要时）与本项目的结论接口一句话。\n"
    "      · 不进 hub（属项目侧文档）：我方数据处理规范、符号映射与直系同源合并、脚本与路径、踩坑与绕法。\n"
    "      · 反例（确曾被要求删除）：说某一个鼠基因旁系家族对应人类单一基因、按符号硬匹配会判成未检出——这是我们的操作规范，不是那篇论文的事实。\n"
    "      · 为什么：wiki 是论文知识库，别人查一篇论文只想看「这篇讲了什么」；混入操作规范会把 hub 变成笔记堆。\n"
    "**0c) 多词 tag 必须用双方括号包裹（2026-11-16 用户令，机械闸门已生效）：**\n"
    "   —— tags 字段里凡含空格的多词 tag（如 degenerative retinal disease）必须写成 `[[degenerative retinal disease]]`；"
    "裸字符串会被 TW5 按空格拆成多个碎片 tag。\n"
    "   —— 多个 tag 用 `[[a]] [[b]]` 逐个包裹；单 token tag 可不加括号。\n"
    "   —— Why：2026-11-16 实错——geographic atrophy 等 3 条目 tags 裸写 `degenerative retinal disease`，"
    "被拆成 degenerative/retinal/disease 三个 tag，用户抓出后才修。\n"
    "   —— 机械闸门：`wiki_publish.py preflight/put` 对『tags 含 ≥2 个裸 token 且无 [[ ]]』直接报 err 拒绝；"
    "自写脚本直连 TWSync 的 PUT 也照此规则自查（readback 后 repr(tags) 核对）。\n"
    "**0d) tag 不允许用空条目（2026-11-16 用户令）：** 挂 tag 前先确认该 tag 在库内是''真实条目''"
    "（存在且正文非空）；不存在或 0 字 → **先把 tag 本身建成条目**（正文至少一句定义 + 挂上级 tag），再挂上去。\n"
    "   —— Why：2026-11-16 我把 optics 那批条目挂到库内 0 条目 0 成员的 `optics` tag 上（等于凭空造 tag），"
    "用户令「tag 不允许用空条目，下次这种情况 tag 也要建条目」。\n"
    "   —— 机械闸门：`wiki_publish.py preflight/put` 的 6d-3 对『本次新挂且无实体条目』的 tag 直接报 err"
    "（既有欠账降 warn，不拦修缮）；全库欠账跑 `python scripts/wiki_tag_entry_scan.py`（exit 1 = 有欠账）。\n"
    "   —— 豁免：`$:/` 系统 tag 与功能 tag（alias-stub / disambiguation / owned）。\n"
    "【缩写一符多义 · 2026-11-16 用户令】两个概念共用同一缩写时：各用全名建条目，缩写本身写成中转条目（两义并列链接，不承载正文）；"
    "全名条目不放该缩写 aliases；正文引用写全名并链对应条目。首例：OCT（organic cation transporter / optical coherence tomography）。\n"
    "【公式必须用 KaTeX · 2026-11-16 用户令】正文里的数学式（含下标/上标/分式）一律写成 $$...$$，KaTeX 只认双美元、单美元会字面显示；反斜杠单层不要翻倍。首例：linkage disequilibrium 的 D/D′/r²。\n"
    "下列为同源记忆清单（gate 会逐条读，此处便于对照）：\n"
    "1) `C:\\Users\\yh109\\Documents\\GitHub\\AI-Agent-Hub\\memory\\knowledge_base.md`\n"
    "   —— 默认走本地 TWSync `localhost:3000/recipes/default/tiddlers/<url-encoded-title>`；\n"
    "   **⚠️ PUT 必须带 `X-Broadcast: 1` header**（否则浏览器收不到 live update，用户看不到改动）；\n"
    "   **⚠️ 新建 tiddler 必须显式传 `created`，并显式写 `modified`**，格式 UTC `yyyyMMddHHmmssSSS`（17 位毫秒）；\n"
    "   **⚠️ 不要写 `modifier` 字段**（作者栏保持干净）；\n"
    "   **⚠️ 时间字段用 UTC**，不要把北京时间直接格式化进去；\n"
    "   **⚠️ 写入动词（加到/写到/完善/做成条目）即授权**，PUT 后 readback，不再二次追问。\n"
    "2) `C:\\Users\\yh109\\Documents\\GitHub\\AI-Agent-Hub\\memory\\tiddlywiki_ingest_workflow.md`\n"
    "   —— 格式标准（首行 `name (parens),`、`!!!` 三级标题、块级前空行、TW5 表格、核心概念加 [[wikilink]]）；\n"
    "   —— **新建/更新任何 tiddler 后递归补空引用**（至少 2 层：当前条目里的链接 → 新填条目里的链接，逐个补齐 404/空/alias-stub 目标）；\n"
    "   —— paper hub 标题必须与 Zotero Better BibTeX Citation Key 字符级一致。\n"
    "3) `C:\\Users\\yh109\\Documents\\GitHub\\AI-Agent-Hub\\memory\\tiddlywiki_css_break.md`\n"
    "   —— **⚠️ title 里一律不用 ASCII 单引号 `'`**，改用 Unicode prime `′`（U+2032）：`5′ cap`、`eRF1′s C domain`。\n"
    "   原因：`$:/LinkStyle/Stylesheet` 把 title 拼进单引号包裹的 CSS 属性选择器且不转义，\n"
    "   含 `'` 的 title 会让 CSS 在此截断，**其后所有自定义样式（含 myStyles 的主题字号）全失效**，\n"
    "   用户会报『主题被改/变回默认』——实际是 CSS 链断裂，**不要去动 $:/palette 或 $:/theme**。\n"
    "   三条进 CSS 的通道都要查：(1) 自身 has[color]；(2) **被带 color 的 tag 标记（最易漏）**；(3) 自身 has[linkstyle*]。\n"
    "   **给带 color 的 tag（gene / protein / paper / cell 等）新增成员后，跑一次审计**：\n"
    "   `python C:/Users/yh109/Documents/GitHub/AI-Agent-Hub/scripts/wiki_css_audit.py`（非 0 退出码=有断裂源）。\n"
    "4) **⚠️ 参考文献必须用 Zotero Better BibTeX citation key 的标准链接（2026-11-02 用户令；2026-11-03 因`thymus/aging`用裸 PMID 被追问后写进本 hook）**\n"
    "   —— 正文引用文献写成 `[[Kousa_2024_Agerelated_epithelial_defects_limit]]` 这种 **paper hub 链接**，"
    "**禁止**把裸 PMID、裸 DOI、裸 citation key 当正文引用（`(PMID 12345678)` 单独顶引用位 = 违规）；\n"
    "   —— 解析链路：`python C:/Users/yh109/Documents/GitHub/AI-Agent-Hub/scripts/wiki_cite_lookup.py --doi|--title|--author --year`"
    "（Zotero 未运行时自动降级 sqlite，此时只能取 title/DOI，取不到 key 要如实说明）；\n"
    "   —— **hub 不存在就当场建，禁止留「hub 待建」占位（2026-12-07 用户令：改建就立马建，不要写成待建）**："
    "顺序 = 查 Zotero（`scripts/wiki_cite_lookup.py`）→ 缺条目就 `POST /connector/saveItems` 入库 → 读全文（PMC/PDF，未读不得建）→ "
    "用 BBT citation key 建 hub → 正文写 `[[key]]`。`wiki_publish.py` 已加机械门禁：正文出现「hub 待建」直接 exit 1；\n"
    "   —— 确实当时建不了（Zotero 不可用 / 无全文）时的合法退路：正文用**纯文本 author-year**（如 Béziat et al. 2021）不链接，"
    "并在交付说明里列清单；**仍然不许写「待建」二字**；\n"
    "   —— **⚠️ 验收陷阱**：preflight 的「citation key 扫描」只查「裸写的 citation key」，用 PMID 写法会**静默通过**——"
    "所以 PASS 不等于引用合规，必须自己逐条确认引用位有没有对应 hub 链接；纯文本 author-year（Zhang et al., 2021j）可保留不链；\n"
    "   —— 分工（2026-11-02 文献管家确认）：hub 生成/维护、批量 relink 归文献管家；维基管家门禁只报错不改正文。\n"
    "\n【专业名词必须写成链接 · 2026-11-22 用户令】正文里凡是\u201c库内已有条目的专业名词\u201d，一律写成 [[链接]]，没有条目就当场建条目："
    "包括中间层术语（cytokine、caspase、receptor、antibody、polysaccharide、protein、plasma、cytosol 这类），"
    "不要因为它们\u201c太常见\u201d或\u201c只是陪衬\u201d就留成裸文本。反例：LPS 条目写了 cytokine release 却没链 [[cytokine]]，被用户当场指出。"
    "自检：写完通读一遍，逐个专业名词问\u201c库里有条目吗\u201d，有就链。\n"
    "\n【完整术语不可拆开链接 · 2026-11-22 用户令】带编号/后缀的完整专名必须整体成链：写 [[caspase-4]] 不写 [[caspase]]-4；"
    "同理 [[caspase-11]]、[[IL-6]]、[[TLR4]]-MD-2 里的 TLR4、[[CD4+ T cell]]。把术语的一部分拆出来链、剩下半截留裸文本，等于链错了实体。"
    "反例：LPS 条目写成 [[caspase]]-4，被用户当场指出。自检：搜 \\]\\]- 与 \\]\\][A-Za-z0-9] 两种模式，命中就说明在拆词。\n"
    "\n【实体条目必须带类型 tag · 2026-11-30 用户令】基因 / 蛋白 / 细胞这类实体条目，tags 里**必须有类型 tag**"
    "（gene / protein / cell …），领域 tag 与之并存：`[[HIF]] [[protein]]`、`[[apolipoprotein]] [[protein]]`；"
    "只写领域 tag 就是漏。"
    "   —— 挂 `protein` 的硬要求：① `gene` 字段 = `[[X]]`（publish 传 `--gene-field \"[[X]]\"`）；"
    "② 定义句含「由 [[X]] 基因编码」或「encoded by (the )[[X]] gene」——**缺 `gene` 二字会被闸门直接拦**。"
    "   —— 挂 `gene` 的硬要求：① `protein` 字段 = `[[X]]`（传 `--protein-field \"[[X]]\"`）；② 独立一行「蛋白产物: [[X]]」。"
    "   —— **不要拿老条目的缺失当规范**：HIF 家族 4 条（HIF-1α / HIF-2α / HIF-1 / HRE）当年只挂 `HIF`，属遗留不一致；"
    "库内带 `protein` 的 416 条、带 `gene` 的 430 条，双挂是常态（ApoE、BRD4、STING 都是 `['领域 tag', 'protein']`）。"
    "   —— Why：2026-11-30 我把 HIF-2α 扩写 2,525 字却只挂 `[[HIF]]`，被用户问「为啥不加 protein tag」。"
    "类型 tag 是「列出全部蛋白条目」这类反查视图的唯一索引，缺了就等于从该视图消失。"
    "\n完成后 readback 主条目、alias-stub、支撑条目、缺失 wikilink 和 modifier，再报告结果。"
)


def _session_id() -> str:
    return str(os.environ.get("DSH_SESSION_ID") or "").strip()


def _is_wiki_writer(sid: str) -> bool:
    """白名单判定；文件缺失/损坏一律返回 False（保守：当作不是管家）。"""
    if not sid:
        return False
    try:
        with open(WRITERS, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return False
    if isinstance(data, dict):
        ids = data.get("sessions") or []
    else:
        ids = data
    return sid in {str(x).strip() for x in ids if str(x).strip()}


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not TRIGGER.search(prompt):
        return
    sid = _session_id() or str(data.get("session_id") or "")
    out = MSG if _is_wiki_writer(sid) else ROUTING
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": out,
                }
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()