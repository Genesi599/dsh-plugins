# dsh-agent-tasks

AI-Agent-Hub 的**任务线 + agent 通信**工具集，共 **12 个 MCP 工具**。

## 工具清单

| 工具 | 作用 |
|---|---|
| `taskline_list` | 列出所有任务线 |
| `taskline_create` | 新建任务线（标题须带「<项目> · <成员>｜<任务名>」） |
| `taskline_prompt` | 给某条线派活；默认 `mode:'triage'`（目标在跑就开分诊分身，不干等） |
| `taskline_messages` | 读某条线最近消息（带 eventId） |
| `taskline_rename` | 改线标题 |
| `taskline_archive` | 归档/恢复任务线（分身归档会自动落交接档案） |
| `taskline_wait` | 等某条线状态变化（例外工具，默认不用） |
| `taskline_goal_status` | 查某会话的 goal |
| `agent_message` | 给任意 agent 直接发消息（跨项目可用） |
| `resume_session` | 让会话从断点续跑 |
| `routing_put` | 把用户消息归到任务线 |
| `vision_read` | 纯文本模型的视觉兜底（能收图的模型不要用它） |

另含**管理者协议注入**：标题以 ` · Yat2` 结尾的会话，在第一次模型步骤注入一段管理者协议
（建 agent、派活、维护黑板、回报格式 ≤5 行）。

## 依赖

- `dsh-hub-core`（peer）

本包是**与 core 并列的第二个必装包**：`dsh-queue-triage`、`dsh-clone-handoff` 都依赖它。

## 状态

实现目前在 `hub-desktop-ui/index.js` 的工具注册点：`taskline_list:5786` … `vision_read:7435`
（共 12 处），管理者协议 `managerProtocol:232`。本包为占位，下一步搬入；
搬入后**工具只能注册一次**，其余包通过 `ctx.get('agentTasks')` 调用。

## 已知坑（读消息 / 派单模板）

- **`taskline_messages` 恒返「没有消息」的根因（2026-11-10 修）**：两个叠加——①旧实现只读
  活会话的 `session.events`；②持久日志把回复存成 `assistant/chunk` 的 block-end，正文**不在**
  `data.message.content`。修法：走 `dsh-hub-core` 的 `readSessionEvents`（活 + 冷都能读）+
  `compactSessionEvents` 重建正文。判据：`/sync/messages` 能读到而 `taskline_messages` 读不到 =
  读法问题，不是会话空。
- **`compactSessionEvents` 返回 `{ events, lastSeq, streaming }`，不是数组**（`Array.isArray()` 判空会漏）。
- **它会把插件注入的 `user/message`（`source.kind !== 'user'`）过滤掉**，所以「原始 64 条 → 可展示 11 条」
  是正常的，不是丢消息。
- **eventId 恒为 `seq`**（真实事件没有 `id`/`key`），压缩后仍保留 `seq`，路由键不会漂移。
- **§20 用户可见验收**：`taskline_create` / `taskline_prompt` 的 description 里已写死模板
  （可打开产物 / 可复现命令输出 / 重启后一步核验），**禁自证式验收**。

## License

MIT
