/**
 * dsh-hub-core — AI-Agent-Hub 系列 DSH 插件的公共底座。
 *
 * 这里**只放**无 UI、无工具注册、无后台循环的纯 Host 侧原语：
 *   - 仓库根定位（hostRoot / PLUGIN_REPO_ROOT / .hub/projects 路径工具）
 *   - 会话标题解析（`<项目> · <成员>｜<标签>`）
 *   - 会话事件读取（readSessionEvents / compactSessionEvents）
 *
 * 依赖它的包（若都装了，就有了完整的 AI-Agent-Hub 体验）：
 *   dsh-project-room     项目分组 / 侧栏 / 房间
 *   dsh-agent-tasks      taskline_* 等 12 个 MCP 工具
 *   dsh-queue-triage     queue 分诊
 *   dsh-clone-handoff    分身归档 + 交接档案
 *   dsh-desktop-watchdog 桌面重启看门狗
 *   dsh-sync-bridge      跨机 git 同步（默认关）
 *
 * 设计约束（拆包时定的）：本包**不注册任何 slot / tool / route**，所以它可以被任何组合
 * 安全地 peer 依赖；缺本包时各插件应在 apply() 里 console.warn 后静默退出，不能白屏。
 */
export {
  QUEUE_TRIAGE_TAG,
  projectOfSessionTitle,
  agentNameOfTitle,
  isQueueTriageTitle,
  triageDecisionOf,
  cloneBaseOf,
  cloneLabelOf,
} from './title.js';

export {
  PLUGIN_REPO_ROOT,
  HOST_ROOT_VIA,
  hostRoot,
  projectsDir,
  boardPath,
  tasksPath,
  routingPath,
  handoffsDir,
} from './host-root.js';

export {
  readSessionEvents,
  compactSessionEvents,
  compactSessionEventsCached,
  clearSessionCompactionCache,
  getSessionCompactionCacheStats,
  collectSubagentStarts,
} from './session-events.js';
export {
  pendingModelFile,
  readPendingModelSelections,
  writePendingModelSelections,
  pendingSelectionPayload,
} from './model-pending.js';

// 任务线 / 投递判定的纯逻辑（2026-11-10 从 hub-desktop-ui 搬出）

// DSH 运行时辅助（2026-11-10 第 3 批从 hub-desktop-ui 搬出）
export {
  PLUGIN_NAME,
  deepFreeze,
  titleOf,
  noticeMessage,
  AVATAR_POOL,
  RESUME_PROMPT,
  globalAvatarsPath,
  readGlobalAvatars,
  writeGlobalAvatar,
  resumeLedgerPath,
  resumeSweepState,
  recordResumeSweep,
  ensureMemberAvatar,
  interruptedReasonDetailed,
  ensureLiveSession,
} from './runtime.js';
export {
  INTERRUPT_IDLE_WAIT_MS,
  RESUME_MAX_PER_BOOT,
  ARCHIVE_MIN_AGE_MS,
  AUTO_ARCHIVE_DEFAULT_ROUNDS,
  applyTaskStatusMutation,
  shouldSkipResumeByLedger,
  looksTaskSpecificName,
  deliveryConclusion,
  goalDirective,
  writeJsonAtomic,
  readJsonForWrite,
  readTaskFile,
  renderTasklinePrompt,
  safeProjectName,
  projectDirOf,
  projectTasksPathOf,
  readRegisteredSessionIds,
  planDelivery,
  guardRoutingFile,
  cleanCloneRegistry,
  setTaskGoal,
  purgeOrphanCloneAvatars,
} from './tasks.js';
export {
  parseBoardLanes,
  patchBoardLane,
  patchLaneInBoard,
  syncBoardLanes,
  lanesToTaskFile,
  slugOf,
  stateToTaskFields,
  taskFieldsToState,
  LANE_STATES,
} from './board-lanes.js';

/** 包版本（诊断用；与 package.json 同步维护）。 */
export const CORE_VERSION = '0.1.0';

// 会话治理（2026-11-10 第 6 批从 hub-desktop-ui 搬出）
export {
  ARCHIVE_KEEP_MAX,
  dedupeActiveTitles,
  pruneArchivedSessions,
} from './sessions.js';

// 续跑（2026-11-10 第 7 批从 hub-desktop-ui 搬出）
export { rearmDisarmedGoals, resumeInterruptedSessions } from './resume.js';

// goal 轮次用满 → 自动删掉重建（2026-11-11 用户令）
export {
  GOAL_ROUND_LIMIT_CODE,
  GOAL_REBUILD_MAX_CHAIN,
  GOAL_REBUILD_MIN_INTERVAL_MS,
  goalRebuildLedgerPath,
  goalRebuildState,
  recordGoalRebuild,
  isRoundLimitExhausted,
  buildRebuiltObjective,
  planGoalRebuild,
  rebuildExhaustedGoals,
  watchExhaustedGoals,
} from './goal-rebuild.js';
