# -*- coding: utf-8 -*-
"""UserPromptSubmit hook:检测富集分析意图,命中则注入"富集结果展示前审 term 合理性"规则(2026-06-16 用户明确)。

触发 = prompt 含富集分析关键词(富集 / enrichment / GSEA / KEGG / Reactome / gseapy / clusterProfiler / GO term…)。
注入走 stdout JSON additionalContext(Claude Code hook API)。规则全文见 preferences_bioinfo_workflow.md / drawing_standards_checklist.md(第12节)。

Why:富集工具只按统计显著性返回 term,常混入与组织 / 方向无关的假阳性 / 泛通路;展示前要按组织 context + 变化方向筛,只留可解释子集。memory 易漏轮,hook 命中关键词强制注入。
"""
import json, sys, re

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

ENRICH = re.compile(
    '富集|enrichment|enrich|GSEA|gseapy|clusterProfiler|KEGG|Reactome|'
    'gene ontology|GO term|over-representation|overrepresentation|通路富集|通路分析|pathway analysis',
    re.IGNORECASE,
)

MSG = """【富集结果审查规则 · 命中富集分析】展示任何富集结果(GO / KEGG / Reactome / GSEA 的 term / pathway,图或表)前,先逐条审 term 合理性、筛掉不合理的再展示:
- ① term 是否合理(不是 "metabolic process" 这类顶层泛词 / 噪声 / 无意义 term)
- ② 是否符合当前组织 / 细胞类型(脑组织出"精子发生 / 骨骼肌收缩"高度可疑 = 背景基因集 artifact)
- ③ 是否符合变化方向(上调基因集的 term 要与"上调"语义一致,方向矛盾的存疑)
- 不合理的筛掉、只展示合理子集;caption 注明做过 term 筛选;不贴工具原始 top-N;拿不准标「待核」。
- 完整规则见 preferences_bioinfo_workflow.md / drawing_standards_checklist.md(第12节)。"""


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)
    if data.get('hook_event_name') != 'UserPromptSubmit':
        sys.exit(0)
    text = data.get('prompt', '') or ''
    if not text or not ENRICH.search(text):
        sys.exit(0)
    print(json.dumps(
        {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": MSG}},
        ensure_ascii=False,
    ))
    sys.exit(0)


if __name__ == '__main__':
    main()
