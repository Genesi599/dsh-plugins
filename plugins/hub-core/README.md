# dsh-hub-core

AI-Agent-Hub 系列 DSH 插件的**公共底座**：只放无 UI、无工具注册、无后台循环的纯 Host 侧原语。

## 里面有什么

| 模块 | 导出 | 作用 |
|---|---|---|
| `title.js` | `projectOfSessionTitle` / `agentNameOfTitle` / `isQueueTriageTitle` / `triageDecisionOf` / `cloneBaseOf` / `cloneLabelOf` / `QUEUE_TRIAGE_TAG` | 解析 `<项目> · <成员>｜<标签>` 这套会话标题约定 |
| `host-root.js` | `PLUGIN_REPO_ROOT` / `HOST_ROOT_VIA` / `hostRoot` / `projectsDir` / `boardPath` / `tasksPath` / `routingPath` / `handoffsDir` | 定位 AI-Agent-Hub 仓库根与 `.hub/projects/` 下的各文件路径 |
| `session-events.js` | `readSessionEvents` / `compactSessionEvents` | 读会话事件流（Host 端） |
| `goal-rebuild.js` | `rebuildExhaustedGoals` / `watchExhaustedGoals` / `isRoundLimitExhausted` / `planGoalRebuild` / `GOAL_REBUILD_MAX_CHAIN` | goal 轮次用满 → `clear` 旧 goal + `create` 同 objective 的新 goal（防死循环账本 `.hub/goal-rebuild-ledger.json`） |

## 依赖它的包

装了下面这些，就有了完整的 AI-Agent-Hub 体验；**只装 `dsh-project-room` 也能用**（有项目分组/侧栏/房间，但没有多 agent 调度）。

| 包 | 提供 |
|---|---|
| `dsh-project-room` | 项目分组、侧栏项目行/成员芯片/分身树、房间 overlay |
| `dsh-agent-tasks` | `taskline_*` 等 12 个 MCP 工具 + 管理者协议注入 |
| `dsh-queue-triage` | queue 分诊（消息先分诊再分流） |
| `dsh-clone-handoff` | 分身归档 + 交接档案 + 测试会话自动归档 |
| `dsh-desktop-watchdog` | 桌面重启看门狗 |
| `dsh-sync-bridge` | 跨机 git 同步（默认关） |

## 设计约束

1. **本包不注册任何 slot / tool / route** —— 所以它可以被任何组合安全地 peer 依赖。
2. **缺本包时各插件必须优雅降级**：在 `apply()` 里 `ctx.get('...')` 失败就 `console.warn` 后静默退出，**不能白屏**。
3. **`.hub/projects/` 下的路径是兼容契约**：`tasks.json` / `routing.json` / `board.md` / `clone-handoffs/` 的**位置不能改**，否则老用户的历史数据读不到。

## License

MIT
