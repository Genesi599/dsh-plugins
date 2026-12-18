# dsh-queue-triage

**queue 分诊**：消息到达一个**正在运行**的会话时，先起一个一次性分诊分身判断该怎么落地，
避免直接排队等它跑完当前轮（迟到就白干）。

## 触发范围（2026-11-11 起）

分诊入口 `handleHumanMessage` 吃**两类**消息，都**立即**分诊（不等当前轮结束）：

| 来源 | 识别 | 处置 |
|---|---|---|
| 真人（输入框 / 手机同步） | `source.kind === 'user'` 且 `source.rpcId` 不是 `agent-msg-` | A/B/C |
| 其他 agent 的 `agent_message` | `source.rpcId` 前缀 `agent-msg-`（`hub-agent-tasks/index.js:203` 的 requestId 原样回显），或正文以 `【来自 …】` 开头 | A/B/C |

agent 来源的三处口径差异（写进任务书，见 `buildQueueTriagePrompt`）：① 不把这条当用户需求复述；
② A 类正文必须带全要点（原消息照样被摘掉，主线看不到）；③ C 类**静默结束**，不回 `agent_message`。

**排除规则（硬，任一条命中就 `SKIP(self-steer)`）**：

1. `【来自 <…｜queue分诊-NNNNNN>】` —— 分诊线自己的分身投的（标题带 `QUEUE_TRIAGE_TAG`
   = `queue分诊`，或在途分诊台账 `queueTriageRegistry` 里登记过的标题）；
2. 正文以 `【分诊…】` / `【用户追加消息…】` 开头 —— 分诊产物本身；
3. `source.rpcId` 前缀 `hub-` —— 插件自己投的（`taskline_prompt` / 群聊 / 提醒 / 分诊结论）；
4. 目标会话标题本身是分诊线 → 永不二次分诊。

`【用户追加消息` 是 2026-11-09 补的第 4 个条件——之前漏了，导致熔断兜底自己产生的 steer 回流没被挡住。
2026-11-11 之前第 1 条是**一刀切**的 `text.startsWith('【来自')`，把所有正常 agent_message 也挡在
分诊门外（它们于是直接插进主线当前轮，违反成员协议「运行中收到别的 agent 消息不打断主线」）。

## 去重（2026-11-11）

同一条消息会经两条通道各来一次：`agent/inbox/inserted`（`agent/inbox/inserted` → `REC(inbox)`）与
持久日志 `session/event` 的 `user/message`（`REC(log)`），实测相隔 ~2 s。若两次都进分诊，同一条消息会被
判两遍 → 主线收到两条。现按 `messageId` 去重（10 分钟窗口，`markTriaged` / `alreadyTriaged`）；
分诊没落地（REMOVE-FAIL / SPAWN-FAIL）会 `unmarkTriaged` 让第二条通道重试。

## 三选一

| 结论 | 动作 |
|---|---|
| **A** 同一件事的纠偏/补充/紧急 | `taskline_prompt {mode:'steer'}` 插进主线当前轮，**只发结论+要点，不抄原话**（原话已被摘掉，主线看不到） |
| **B** 与主线不同的新任务 | `taskline_create` 新建任务线承接，**分诊者自己不做** |
| **C** 不需要动作（问候/致谢/闲聊） | 什么都不做 |

## 防套娃（关键）

守卫在分诊入口（见上方「排除规则」）。分诊分身自己的动作会回到主线，可能被当"真人消息"再分诊 →
无限套娃，所以 `queue分诊` 是**硬标记**：分诊线的标题必须带它，发送方标题里带它的消息一律不再分诊。

**熔断已按用户要求整块删除**（2026-11-09）：原先「同会话 10 分钟起 3 次分诊就退化为直接 steer」，
用户确认套娃已有守卫后不再需要。

## 依赖

- `dsh-hub-core`（peer）
- `dsh-agent-tasks`（peer，**必须**：分诊要调 `taskline_create` / `taskline_prompt`）

## 状态

`createQueueTriage()` 工厂在 `hub-queue-triage/index.js`（29 个函数），由 `hub-desktop-ui` 的
`apply()` 注入 `state` / `deps` 后调用；任务书构造函数 `buildQueueTriagePrompt` 仍留在
`hub-desktop-ui/index.js`（模块级 export，可单测）。

## 版本

- **0.1.2**（2026-11-11）触发面扩展：跨 agent 的 `agent_message` 也立即分诊；分诊线自己的消息硬排除；
  双通道按 messageId 去重。

## License

MIT
