# -*- coding: utf-8 -*-
"""UserPromptSubmit hook: folk 前缀触发分支对话 prompt 生成模式。"""
import json
import re
import sys

try:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

FOLK_RE = re.compile(r"^\s*folk(?:\s+|[:：,，;；.!！?？-]|$)", re.IGNORECASE)

MSG = """【folk 分支对话提示词模式】

用户本轮用 `folk` 作为前缀时,不要直接执行 `folk` 后面的任务。当前对话只做一件事:生成一段可复制到新分支对话的提示词。

输出要求:
1. 先提取 `folk` 后面的真实任务;如果用户只写了 `folk`、没有任务,只问一句需要分支处理什么任务。
2. 生成一个完整的中文分支对话 prompt,放在 fenced code block 里,方便用户复制。
3. 这个 prompt 必须包含:
   - 分支对话的任务目标和验收标准;
   - 当前主对话里与任务相关的上下文、路径、文件、已知约束和禁止事项;
   - 要求分支对话先读取必要记忆/项目指令/真实文件,不要凭印象;
   - 要求分支对话完成后验证产物或说明未验证原因;
   - 要求分支对话最后输出一段固定标题 `## 合并回主对话的提示词`,其中把所有新增信息压缩成可粘回主对话的一段 prompt。
4. 合并回主对话的提示词必须要求分支总结:完成了什么、改了哪些文件/路径、运行了哪些命令和真实结果、生成了哪些产物/链接、新增事实/决策/约定、阻塞/风险、建议主对话接下来做什么。
5. 当前对话不要承诺已经创建分支,也不要自己执行分支任务。"""


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        sys.exit(0)

    if data.get("hook_event_name") != "UserPromptSubmit":
        sys.exit(0)

    prompt = str(data.get("prompt") or "")
    if not FOLK_RE.search(prompt):
        sys.exit(0)

    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": MSG,
        }
    }, ensure_ascii=False))
    sys.exit(0)


if __name__ == "__main__":
    main()
