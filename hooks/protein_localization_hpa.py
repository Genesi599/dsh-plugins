# -*- coding: utf-8 -*-
"""UserPromptSubmit / PreToolUse hook: 蛋白亚细胞定位判定必须先走 HPA 口径。

Why（2026-12-03）:
  用户明确令「以 HPA 为准，UniProt 做补充」（2026-11-20 两次：`preferences` 落到
  `memory/b_cell_ligand_driver.md:80-104` + `bone_marrow_aging.md:201`）。
  2026-12-03 侯彭姣胞饮囊泡蛋白组，我用 UniProt 的 TRANSMEM + Subcellular location
  做了全部定位/膜蛋白判定，**全程没查 HPA**，被用户当场指出。根因是这条规则只写在
  B 细胞/骨髓两个专题里，做别的项目时读不到——所以改成 hook 全局注入。

触发条件（任一）:
  - UserPromptSubmit 的 prompt 含蛋白定位/膜蛋白/分泌/亚细胞等关键词
  - PreToolUse 要写的脚本内容含 HPA 相关分析但未提 HPA（被动提醒）

注入内容: 三层判定规则 + HPA 数据路径 + 已知坑。
"""
import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding='utf-8', errors='replace')
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

# 蛋白定位/膜判定相关信号
SIGNALS = re.compile(
    r'(亚细胞定位|细胞定位|定位注释|膜蛋白|跨膜|transmembrane|TMHMM|DeepTMHMM|'
    r'分泌蛋白|分泌型|secretome|胞外|extracellular|'
    r'细胞膜|质膜|内体|溶酶体|囊泡膜|endosome|lysosome|'
    r'UniProt|uniprot|HPA|Human\s*Protein\s*Atlas|蛋白图谱|'
    r'蛋白组|proteom|质谱|ProteinPilot|MaxQuant|DIA-?NN|'
    r'核蛋白|线粒体蛋白|定位分布|localization)', re.I)

# 脚本内容信号（PreToolUse 用）
CODE_SIGNALS = re.compile(
    r'(Subcellular.{0,10}location|ft_transmem|TRANSMEM|ana_?locali|'
    r'GO.{0,10}cellular.{0,10}component|go_c\b|secretome|secreted)', re.I)

MSG = """【蛋白定位判定 · 必须 HPA 优先（用户令 2026-11-20，2026-12-03 因违反被指出）】

用户规则原文：「以 HPA 为准，UniProt 做补充」。
出处：`memory\\b_cell_ligand_driver.md:80-104`、`memory\\bone_marrow_aging.md:201`。
参考实现：`projects-yh/B_Cell_Aging/B_cell_spatial/scripts/annotate_secretome_hpa_uniprot.py`

**判定顺序（四层，不可跳过前两层直接用 UniProt）**
1. **HPA `Extracellular location` = "Predicted to be secreted"** → 判 Secreted
2. 否则查 **HPA Main location**（Cell Atlas v25.1），**`Reliability=Uncertain` 一律不采信**
3. 仍无结论 → **UniProt CC 兜底**
4. 全无覆盖 → 记 `Unresolved`（不要硬猜）

**为什么不能只用 UniProt**：UniProt 的 Subcellular location 含大量计算推断
（ECO:0000305）与多定位并列（如 GAPDH 同时标 Cytoplasm 和 Nucleus），
直接按"含 Nucleus 就算核蛋白"会把胞质高丰度酶误算成核蛋白。

**为什么不能只看 HPA Main location**：HPA Main 对分泌蛋白记的是 ICC 观察到的
分泌通路或核内滞留（例 IL15 的 Main = Nuclear speckles），必须用
`Extracellular location` 列判断分泌，否则分泌蛋白会被判成核蛋白。

**已知坑（同源/跨物种）**：UniProt REST 批量查询必须写
`(gene_exact:A OR gene_exact:B) AND organism_id:9606 AND reviewed:true`
——OR 组不加括号时 AND 只作用于最后一个基因，会拉回小鼠/牛/斑马鱼同源序列
（实测 CCL5 命中 Q91ZL1 等 60+ 条跨物种记录，定位全错）。

**本地 HPA 数据**：`D:\\Projects\\ref\\HPA_secretome_full.tsv`（2,520 基因）、
PrimCell 的 `proteinatlas.tsv`（20,162 × 119 列，含 Subcellular main location）。
动手前先确认文件存在与列名，不要凭记忆写列号。
"""


def main():
    try:
        data = json.loads(sys.stdin.read() or '{}')
    except Exception:
        sys.exit(0)

    event = data.get('hook_event_name', '')
    fired = False

    if event == 'UserPromptSubmit':
        prompt = data.get('prompt', '')
        if prompt and SIGNALS.search(prompt):
            fired = True

    elif event == 'PreToolUse':
        tool = str(data.get('tool_name', ''))
        if tool in ('Write', 'Edit', 'MultiEdit', 'write', 'edit', 'str_replace_editor'):
            blob = json.dumps(data.get('tool_input', {}), ensure_ascii=False)
            # 脚本里出现定位分析关键词，且没提 HPA → 提醒
            if CODE_SIGNALS.search(blob) and not re.search(r'\bHPA\b', blob):
                fired = True
                # 已经在查 HPA 的不再打扰
            if re.search(r'\bHPA\b', blob):
                fired = False

    if not fired:
        sys.exit(0)

    out = {
        "hookSpecificOutput": {
            "hookEventName": event or "UserPromptSubmit",
            "additionalContext": MSG,
        }
    }
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0)


if __name__ == '__main__':
    main()