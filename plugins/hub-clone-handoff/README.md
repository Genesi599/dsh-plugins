# dsh-clone-handoff

分身（clone session）**归档时的交接档案**：归档动作发生时，机械抽取该分身**全部 assistant 输出**
写到 `.hub/projects/<项目>/clone-handoffs/<分身名>-<YYYYMMDD-HHmm>.md`，供父 agent 事后 grep。

## 为什么需要

DSH 没有删除会话的 API，分身只能"归档"；归档后信息就埋在历史会话里没人看。
交接档案把成果落成普通 Markdown 文件，`grep` 就能找到。

## 一个实测坑（2026-11-09）

`session-51e9dedd`（「讲解已启用插件各自作用」）21:12:16 归档时读到 **0 条 assistant 消息**，
但它的 `session.v4.jsonl.zstd` 在 **21:12:18** 才落盘（263 KB，内容齐全）——**归档早于持久化 2 秒**。

修法：先读一次，若 0 条则 `await 1200ms` 重读（最多 2 次），重试时重新取 session 引用。

## 状态

实现目前在 `hub-desktop-ui/index.js`：`collectEvents`（原 L1401）、`writeCloneHandoff`（原 L1427）、
调用点（原 L7031-7051，含上述重试兜底）。本包为占位，下一步整块搬入。

## License

MIT
