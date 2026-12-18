/**
 * DSH 运行时辅助：消息构造、会话标题、头像账本、续跑台账。
 *
 * 2026-11-10 第 3 批从 hub-desktop-ui 搬出。这批的共同点：都**不依赖插件自身的模块级状态**，
 * 只用 node 内置 + 传入的 ctx/root。搬出的目的是让 12 个 MCP 工具的依赖闭包逐步落到 core。
 *
 * 搬入清单（原 hub-desktop-ui/index.js 行号）：
 *   deepFreeze            L401
 *   titleOf               L436
 *   noticeMessage         L419
 *   AVATAR_POOL           L1118
 *   RESUME_PROMPT         L1497
 *   globalAvatarsPath     L1136
 *   readGlobalAvatars     L1141
 *   writeGlobalAvatar     L1149
 *   resumeLedgerPath      L1762
 *   resumeSweepState      L1970
 *   recordResumeSweep     L1971
 */
import { randomUUID } from 'node:crypto';
import { appendFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';

import { hostRoot } from './host-root.js';
import { readJsonForWrite, writeJsonAtomic } from './tasks.js';

/** 本系列插件在 notice 消息里的 source.kind 前缀（原 hub-desktop-ui 的 `name` 常量）。 */
export const PLUGIN_NAME = 'ai-agent-hub-project-manager';

/** 深度冻结（构造不可变消息用）。 */
export function deepFreeze(value) {
  if (value && typeof value === 'object' && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}

/** 取某 agent 的会话标题（取不到返回空串）。 */
export function titleOf(ctx, agent) {
  const sessions = ctx.get('sessions');
  const store = sessions && typeof sessions.get === 'function' ? sessions : undefined;
  const session = store ? store.get(agent.id) : undefined;
  if (!session) return '';
  const titles = ctx.get('sessionTitle');
  const snapshot = titles && typeof titles.get === 'function' ? titles.get(session) : undefined;
  return String((snapshot && snapshot.title) || '');
}

/** 构造一条 notice 消息（不可变；source.kind = `plugin:<插件名>`）。 */
export function noticeMessage(text, summary = 'project-manager') {
  return deepFreeze({
    id: randomUUID(),
    role: 'user',
    content: [{ type: 'text', text }],
    source: {
      kind: `plugin:${PLUGIN_NAME}`,
      form: 'notice',
      summary,
    },
  });
}

/** 分身头像候选池。 */
export const AVATAR_POOL = ['🛠️', '🎨', '🧬', '📊', '📚', '🧩', '🗂️', '🧪', '🔬', '🧠', '📐', '🧭', '🛰️', '⚙️', '🦾', '🧑‍💻'];

/** 续跑提示词（DSH 重启后让会话从断点继续）。 */
export const RESUME_PROMPT = '【续跑】上一轮被 DSH 重启打断。**第 0 步必须先恢复目标，再干别的**——调 `get_goal` 看当前目标：\n'
  + '· 读到 `active` / `paused` 且 `activation` 是 `disarmed` → **立刻** `update_goal {action:"resume"}` 重新武装；\n'
  + '  （DSH 在每次 session resume/fork 时会**自动 disarm** 目标，这是安全设计；不 rearm 就等于目标被暂停，\n'
  + '   用户看到的「goal 老是自己暂停」就是这么来的）\n'
  + '· 读到 `complete` / `blocked` → `update_goal resume` **会报错**（`cannot resume … from phase complete`），\n'
  + '  **不要反复试 resume**；确认这件事仍需继续，就 `create_goal` 新建一个目标再推进。\n'
  + '· 没有目标 → 跳过本步，直接继续。\n'
  + '恢复目标后再只读核对当前状态（文件/进程/会话），继续未完成的步骤；已完成的部分不要重做。';

/** 全局头像账本路径：`<root>/.hub/avatars.json`。 */
export function globalAvatarsPath(root = process.cwd()) {
  return join(root, '.hub', 'avatars.json');
}

/** 读全局头像账本（缺失或损坏返回空对象）。 */
export function readGlobalAvatars(root = process.cwd()) {
  const read = readJsonForWrite(globalAvatarsPath(root));
  if (!read.ok) return {};
  const value = read.value;
  return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}

/** 写一个成员的头像到全局账本；已相同则直接返回 true。 */
export function writeGlobalAvatar(name, emoji, root = process.cwd()) {
  if (!name || !emoji) return false;
  const file = globalAvatarsPath(root);
  const read = readJsonForWrite(file);
  const data = read.ok && read.value && typeof read.value === 'object' && !Array.isArray(read.value)
    ? read.value : {};
  if (data[name] === emoji) return true;
  data[name] = emoji;
  try {
    mkdirSync(dirname(file), { recursive: true });
    writeJsonAtomic(file, data);
    return true;
  } catch (error) {
    console.warn(`[hub-core] writeGlobalAvatar failed: ${String(error)}`);
    return false;
  }
}

/** 续跑台账路径：`<repo>/.hub/resume-ledger.json`。 */
export function resumeLedgerPath(ctx) {
  return join(hostRoot(ctx), '.hub', 'resume-ledger.json');
}

/** 最近一次续跑扫描的状态（进程内，供 /hub 诊断读）。 */
export const resumeSweepState = { last: null };

/** 记录一次续跑扫描：写进程内状态 + 追加 `.hub/resume-sweep.log`。 */
export function recordResumeSweep(ctx, payload) {
  const entry = { at: new Date().toISOString(), ...payload };
  resumeSweepState.last = entry;
  try {
    const logFile = join(hostRoot(ctx), '.hub', 'resume-sweep.log');
    try { mkdirSync(dirname(logFile), { recursive: true }); } catch { /* 已存在 */ }
    appendFileSync(logFile, `${JSON.stringify(entry)}\n`, 'utf8');
  } catch { /* 落盘失败不影响扫描本身 */ }
}

// ── 第 5 批（2026-11-10）：头像分配 + 中断判定 ────────────────────────────────────────
import { projectDirOf } from './tasks.js';

/**
 * 保证成员在 tasks.json 的 avatars 里有头像。
 * 原 hub-desktop-ui:1085。**解析失败绝不写回**——旧代码在这里回退成 `{tasks: []}` 再覆盖，
 * 把 14 条任务线 + 18 个头像冲光的根因就是它。
 * 全局表优先（跨项目一致）→ 分身继承父 agent 头像（同头像有意为之）→ 唯一性检查 → 池子兜底。
 * @returns 实际落库的 emoji（失败返回空串）
 */
export function ensureMemberAvatar(project, memberName, root = process.cwd(), preferred = '') {
  if (!project || !memberName) return '';
  const dir = projectDirOf(project, root);
  if (!dir) return '';
  const file = join(dir, 'tasks.json');
  const read = readJsonForWrite(file);
  if (!read.ok) {
    console.warn(`[hub-core] ensureMemberAvatar: ${file} 读取/解析失败，放弃写回以免覆盖：${String(read.error)}`);
    return '';
  }
  const data = read.value;
  const avatars = data.avatars && typeof data.avatars === 'object' && !Array.isArray(data.avatars) ? data.avatars : {};
  const used = new Set(Object.values(avatars));
  // —— 全局表优先：已有该名就直接用，跨项目必然一致 ——
  const globalTable = readGlobalAvatars(root);
  let pick = globalTable[memberName] || '';
  if (!pick) {
    // 分身命名「<成员>｜<任务名>」：继承父 agent 的头像（同头像有意为之，跳过唯一性检查）。
    const forkAt = memberName.indexOf('｜');
    const parentName = forkAt > 0 ? memberName.slice(0, forkAt).trim() : '';
    const inherited = parentName ? (avatars[parentName] || globalTable[parentName] || '') : '';
    pick = inherited || String(preferred || '').trim();
    // 头像不能和别的成员重复：被占了就换一个没被用的
    if (!inherited && pick) {
      const owner = Object.entries(avatars).find(([otherName, emoji]) => emoji === pick && otherName !== memberName);
      if (owner) {
        console.log(`[hub-core] avatar ${pick} for ${memberName} was used by ${owner[0]}; picking another`);
        pick = '';
      }
    }
    if (!pick) pick = AVATAR_POOL.find((emoji) => !used.has(emoji)) || AVATAR_POOL[used.size % AVATAR_POOL.length];
    // 新分配的同步进全局表（真源）
    writeGlobalAvatar(memberName, pick, root);
  }
  // 只并这一个键：tasks 与其余 avatars 原样保留（data 来自磁盘，不做任何默认值注入）
  avatars[memberName] = pick;
  data.avatars = avatars;
  try {
    writeJsonAtomic(file, data);
  } catch (error) {
    console.warn(`[hub-core] ensureMemberAvatar write failed: ${String(error)}`);
    return '';
  }
  return pick;
}

/**
 * 从会话事件尾部判定「这一轮是不是被中断了」，返回 `{reason, interruptedAt}`。
 * 原 hub-desktop-ui:1563。四种判据 a/b/c/d，详见各分支注释。
 * d 分支（悬空回合）是 2026-10-23 修「重启后排队消息先于续跑投递」时加的：
 * DSH 被 taskkill 硬杀来不及写 `turn/end{interrupted}`，旧判据全漏。
 */
export function interruptedReasonDetailed(events, options = {}) {
  const tail = Array.isArray(events) ? events.slice(-80) : [];
  if (tail.length === 0) return { reason: '', interruptedAt: 0 };
  const running = Boolean(options && options.running === true);
  const REQUEST_KINDS = new Set(['user', 'agent-instructions', 'controller']);
  const ABNORMAL = new Set(['interrupted', 'aborted', 'error']);
  let lastRequest = -1;
  let lastAssistant = -1;
  let lastInterrupted = -1;
  let lastTurnEnd = -1;
  let lastTurnEndAbnormal = false;
  let requestAt = 0;
  let assistantAt = 0;
  let interruptedAt = 0;
  let turnEndAt = 0;
  const tsOf = (event) => {
    const t = Number(event && event.time);
    return Number.isFinite(t) && t > 0 ? t : 0;
  };
  for (let i = 0; i < tail.length; i += 1) {
    const event = tail[i];
    if (!event || typeof event.type !== 'string') continue;
    const data = event.data || {};
    if (event.type === 'user/message') {
      const kind = data.source && data.source.kind;
      if (!kind || REQUEST_KINDS.has(kind)) { lastRequest = i; requestAt = tsOf(event); }
    } else if (event.type === 'assistant/message') {
      lastAssistant = i;
      assistantAt = tsOf(event);
      if (data.interrupted === true) { lastInterrupted = i; interruptedAt = tsOf(event); }
    } else if (event.type === 'turn/end') {
      lastTurnEnd = i;
      turnEndAt = tsOf(event);
      const reason = data.reason;
      const kind = typeof reason === 'string' ? reason : (reason && reason.kind);
      lastTurnEndAbnormal = Boolean(kind && ABNORMAL.has(String(kind)));
    }
  }
  // a) 最后一次 turn/end 是异常收尾，且此后没有新请求 → 中断时间 = 该 turn/end 的时间
  if (lastTurnEnd >= 0 && lastTurnEndAbnormal && lastTurnEnd > lastRequest) {
    return { reason: 'turn-interrupted', interruptedAt: turnEndAt };
  }
  // b) 请求发出后既无回复也无收尾（整轮被掐在最早期）→ 中断时间 = 该请求的时间
  if (lastRequest >= 0 && lastAssistant < lastRequest && lastTurnEnd < lastRequest) {
    return { reason: 'user-no-reply', interruptedAt: requestAt };
  }
  // c) 旧式标记 → 中断时间 = 该 assistant/message 的时间
  if (lastInterrupted >= 0 && lastInterrupted > lastRequest) {
    return { reason: 'turn-interrupted', interruptedAt: interruptedAt || assistantAt };
  }
  // d) 悬空回合：最后一个请求之后再没有 turn/end 收尾，而会话此刻并不在跑
  //    （典型是 DSH 被硬杀，来不及写 turn/end{interrupted}）。正在跑的会话不算。
  if (!running && lastRequest >= 0 && lastTurnEnd < lastRequest) {
    const lastAt = tsOf(tail[tail.length - 1]);
    return { reason: 'dangling-turn', interruptedAt: requestAt || lastAt };
  }
  return { reason: '', interruptedAt: 0 };
}

/**
 * 确保会话是「真活」的：不能只看 `sessions.get()` 有没有对象。
 * 原 hub-desktop-ui:1404（私有 helper，12 工具的投递路径都要它）。
 *
 * 2026-10-22 修「投递不唤醒」：会话可能是「已 attach 但 Agent 未 resume / 已停」的状态
 * （重启后或上一轮被掐断），此时 prompt 只把消息排进 inbox，没有循环来取
 * → 消息进了会话流但会话始终 idle（余额监控工程师样本）。
 * 所以**每次都调 resolveAgent**（= 取现有 Agent 或 resume 冷会话），拿到 agent 才算真活。
 */
export async function ensureLiveSession(ctx, controller, sessionId) {
  const live = ctx.get('sessions');
  const id = String(sessionId || '').trim();
  if (!id) return { ok: false, woke: false, error: '缺少 sessionId' };
  const registry = ctx.get('workspaceRegistry');
  const archived = new Set(
    registry && Array.isArray(registry.archivedSessionIds) ? registry.archivedSessionIds.map(String) : [],
  );
  if (archived.has(id)) return { ok: false, woke: false, error: '该会话已归档，先恢复再发消息' };
  const session = live && typeof live.get === 'function' ? live.get(id) : undefined;
  const agentsCtl = controller && controller.agents;
  if (!agentsCtl || typeof agentsCtl.resolveAgent !== 'function') {
    if (session) return { ok: true, session, woke: false };
    return { ok: false, woke: false, error: 'agents.resolveAgent 不可用，无法唤醒冷会话' };
  }
  try {
    const found = await agentsCtl.resolveAgent(id);
    if (found && found.agent) {
      const resumedId = found.agent.session && found.agent.session.id ? String(found.agent.session.id) : id;
      const after = live && typeof live.get === 'function' ? live.get(resumedId) : undefined;
      return { ok: true, session: after || { id: resumedId }, woke: !session, agentReady: true };
    }
  } catch (error) {
    // agent-busy / writer-held 等：能排队就先排队，不阻断投递（老行为兜底）
    if (session) return { ok: true, session, woke: false, agentReady: false };
    return { ok: false, woke: false, error: `唤醒失败：${String((error && error.message) || error)}` };
  }
  if (session) return { ok: true, session, woke: false, agentReady: false };
  return { ok: false, woke: false, error: '唤醒失败：resolveAgent 未返回 agent' };
}
