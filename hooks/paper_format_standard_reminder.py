# -*- coding: utf-8 -*-
"""UserPromptSubmit hook：写综述/论文/docx 报告时统一到「首医格式」标准（2026-11-18 用户令）。

标准来源：首都医科大学《学位论文撰写与印制要求》（2022.7 修订，工作手册 p240–247），
由「博士毕业 · 毕业论文管家」整理为 WRITING_STANDARD.md 与 memory/preferences_paper_format.md。

只注入规则，不读文件不联网；解析失败、非 UserPromptSubmit、不匹配一律 failure-open。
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

ACTION = r"(?:写|改|重写|生成|排版|重排|调格式|润色|定稿|投稿|整理成|做成|导出)"
TARGET = r"(?:综述|论文|学位论文|开题报告|文献综述|报告稿|docx|word|文稿|手稿|manuscript)"
TRIGGER = re.compile(
    rf"(?:{ACTION}.{{0,16}}{TARGET}|{TARGET}.{{0,16}}{ACTION}|"
    rf"(?:格式|排版|参考文献|引用格式|gb/?t\s*7714|vancouver).{{0,16}}(?:规范|标准|统一)|(?:论文格式|综述格式|学术格式|首医格式|学位论文格式))",
    re.IGNORECASE,
)

MSG = (
    "【写作格式统一到首医标准 · 用户令 2026-11-18】这条请求涉及写综述/论文/文档，按统一口径执行。\n"
    "**工具链：正文一律写在 .qmd（Quarto + refs.bib），docx 只是渲染产物，不手工编辑**；模板包 `C:\\Users\\yh109\\OneDrive\\Documents\\paper_template\\`（_quarto.yml / sample.qmd / refs.bib / reference.docx / ccmu-thesis.csl / README.md），复制改名后用 `quarto render index.qmd --to docx`。\n"
    "标准文件：`202509 doctoral\\开题综述\\WRITING_STANDARD.md`；摘要版见 `memory/preferences_paper_format.md`。\n"
    "分档：学位论文用全套（14 项编排、3.8/3.8/3.2/3.2 装订边距、页眉「首都医科大学硕（博）士学位论文」、双面印制）；"
    "**内部技术综述只搬排版+引用+写作规则，页边距保持 2.5 cm、页眉写「项目名 · 内部技术综述」**。\n"
    "**第三档 · 课程作业（任课教师自带模板，如思政课结课论文）：排版、著录、引用方式一律以教师模板为准**"
    "（老师那份常见要求是 4 号字、单倍行距、参考文献带 [J]/[M]、指定邮箱与打包命名），此时**不要套 首医 reference.docx / ccmu-thesis.csl**；"
    "csl 用 `paper_template\\gb7714-numeric.csl`（带 [J]，作者前 3 位+等），字体字号另做一份课程版 reference.docx。"
    "**但正文仍写 .qmd + refs.bib 走 Quarto 渲染**——docx 始终是产物、不手工编辑，否则改一稿就要重写一遍排版脚本。\n"
    "排版：A4；一切标题 16 pt 黑体；正文宋体小四 12 pt、行距 1.5、首行缩进 0.85 cm；表内文字 10.5 pt；"
    "参考文献 12 pt（中文宋体/英文 Times）；页脚居中页码；标题层级不超过三级。\n"
    "参考文献（**不是 GB/T 7714、不是 Vancouver**）：`[序号] 作者. 文题. 刊名, 年, 卷(期): 起~止页.`"
    "——**不加 [J]/[M] 等类型标识**、**作者全部列出不用 et al**、**页码用 `~` 不用 `-`**、DOI 可不写；"
    "刊名单词刊名首字母大写全拼（Hepatology），多词用 PubMed 缩写（J Hepatol）。\n"
    "写作硬规则：缩写首次出现 `中文名（English Full Name，ABBR）`；数字一律阿拉伯数字；"
    "科技名词用全国自然科学名词审定委员会公布名词；外国人名不译中文；国内机构用全称；注释用脚注。\n"
    "基因/蛋白（本课题自定）：人基因全大写斜体 *NID1*、鼠基因首字母大写斜体 *Nid1*、蛋白正体 NID1。\n"
    "已知坑：① bib 作者写 `Curcio, C A`（写成 `Curcio CA` 会被渲染成「CA 等」）；② bib 必须存 volume/issue/pages，"
    "MDPI 无页码走 Crossref 取 article-number；③ python-docx 设字体必须删除 `w:asciiTheme`/`w:eastAsiaTheme`/"
    "`w:hAnsiTheme`/`w:cstheme` 四个属性，否则被主题覆盖；④ 变音字符（ü/á/é/ñ/ö）单独拆 run 设西文字体；"
    "⑤ 不为了满页删内容或压行距；⑥ CSL 的 initialize-with 为空串时会把 `Curcio, CA` 渲染成 `Curcio C`（丢字母），作者必须拆成 `Curcio, C A`。\n"
    "**主题字体清洗必须对渲染产物做**：改 `reference.docx` 的 theme 无效——Quarto/pandoc 渲染时用自己的默认主题重建 `theme1.xml`"
    "（实测模板 29 个字体 vs 产物 46 个，重新出现 等线 Light/游ゴシック Light/新細明體/맑은 고딕）。"
    "流程：`quarto render` → `python -X utf8 fix_theme_fonts.py <产物docx>` → 导出 PDF → `pdffonts` 验收，"
    "只剩 SimSun/SimHei/FangSong/TimesNewRoman 才算干净。脚本在 `paper_template\\fix_theme_fonts.py` 与 `开题综述\\tools\\fix_theme_fonts.py`。\n"
    "验收：27 项在 `开题综述\\tools\\audit_all.py`（裸取 6 个 Word 样式名、缺则 KeyError；靠行首 `^\\[\\d+\\]` 认文献，Word 自动编号会识别 0 条 → [J]/et al 两项假通过；「摘要」须独占一段，否则字数报 0；sections[0] 只查第一节）。**pdffonts 不在 27 项内**，需自行 Word COM 导出 PDF 后跑 pdffonts 看内嵌字体；另需补查：表内 10.5 pt、文末编号与正文引用顺序一致、正文引用上标、w:*Theme 四属性已删。\n"
    "bib 页码坑：**pages 首选写连字符 `{2474-2480}`**——citeproc 自动渲染成全角 `～`，符合首医格式；"
    "若手写裸 `~` 会被 pandoc 的 BibTeX reader 当不换行空格（U+00A0），PDF 里页码变成「2474 2480」；确需 `~` 才写 `{2474\\~{}2480}`。\n"
    "可复用件：`开题综述\\quarto\\reference.docx`（Quarto reference-doc）、`ccmu-thesis.csl`、`tools\\build_bib.py`、"
    "`tools\\audit_all.py`（27 项在 audit_all.py；audit_final.py 只有 6 项）。"
    "**正文一律写 `.qmd` 走 Quarto + bib，docx 只是渲染产物，不手工编辑。**"
)


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(data, dict) or data.get("hook_event_name") != "UserPromptSubmit":
        return
    prompt = str(data.get("prompt") or "")
    if not prompt or not TRIGGER.search(prompt):
        return
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": MSG,
                }
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()