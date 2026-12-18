/**
 * goal 轮次用满 → 自动删掉旧 goal、按原 objective 重建一个新 goal（2026-11-11 用户令）。
 *
 * ## 卡点在哪（实测定位，2026-11-11）
 *  - **轮次上限与 exhausted 判定**：DSH 核心 goal 服务
 *    `app.asar:dsh/node_modules/@deepseek-ai/dsh-goal/lib/types/index.js:342-343`
 *      if (currentState.roundsStarted >= current.maxGoalRounds)
 *        throw new GoalError(`goal "…" exhausted N goal rounds; increase maxGoalRounds before resuming`, 'GOAL_INVALID_TRANSITION')
 *    → `update_goal resume` 只会拿到这条重试也没用的错误。
 *  - **谁把 goal 变成「用满」**：核心 `dsh-goal-round-driver`
 *    `app.asar:…/dsh-goal-round-driver/lib/index.js:135-141`：轮次打满时
 *    `ctx.goals.block(agent, ref, { code: 'round-limit', message: 'Goal reached its configured limit of N rounds.' })`
 *    → phase 变 `blocked` + activation `disarmed`，驱动不再续轮 = 用户看到的「卡住」。
 *  - **工具层没有重建动作**：`dsh-tool-goal` 的 `update_goal` 只有 edit/pause/resume/
 *    complete/blocked，没有 delete/clear；模型侧最多 `edit` 把 maxGoalRounds 调大（人工续命）。
 *
 * ## 本模块做什么
 * 只在插件层补一条自动化闭环，不改核心语义：
 *  ① 检测「轮次打满」：`blocked` 且 `blockedReason.code === 'round-limit'`（驱动专用码），
 *     或 `active`/`paused` 且 `roundsStarted >= maxGoalRounds`（resume 必被拒的老状态）。
 *     **`complete` 永不重建；`blocked` 只有 round-limit 这一个码才重建**——模型自己报的
 *     `model-reported` 阻塞仍按原语义停住等人。
 *  ② 重建：`goals.clear(旧 ref)` → `goals.create({objective: 原目标 + 进度摘要, maxGoalRounds: 同上限})`。
 *     新 goal 拿到**独立新 id**、`phase='active'`、`activation='armed'`（核心 create 的既有行为），
 *     驱动会在 agent 空闲时自动续下一轮。
 *  ③ 防死循环（两道闸，落盘账本 `<root>/.hub/goal-rebuild-ledger.json`）：
 *     - 同一条重建链最多连续重建 `GOAL_REBUILD_MAX_CHAIN` 次，超了打 `gaveUp` 标记并停下（旧 goal 留给人看）；
 *     - 两次重建间隔不小于 `GOAL_REBUILD_MIN_INTERVAL_MS`（退避），防止 maxGoalRounds 极小/立即打满时空转。
 *     「换链」判据：当前 goal id ≠ 账本记的 lastGoalId（人工 create / complete 后重建）→ 计数归零。
 *
 * 关掉：profile 里给 hub-desktop-ui 配 `config.autoRebuildExhaustedGoals: false`。
 * 单测：`node test/goal-rebuild.test.mjs`。
 */
import { appendFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';

import { hostRoot } from './host-root.js';
import { readJsonForWrite, writeJsonAtomic } from './tasks.js';

/** 核心 goal-round-driver 轮次打满时使用的阻塞码（唯一会自动重建的 blocked 码）。 */
export const GOAL_ROUND_LIMIT_CODE = 'round-limit';

/** 同一条重建链最多连续自动重建几次（超过即放弃，旧 goal 留着等人工）。 */
export const GOAL_REBUILD_MAX_CHAIN = 3;

/** 两次自动重建之间的最小间隔（退避，防 maxGoalRounds 极小导致的空转）。 */
export const GOAL_REBUILD_MIN_INTERVAL_MS = 30 * 1000;

/** 收到 round-limit 事件后等多久再动手（让 goal commit / activation 落稳）。 */
export const GOAL_REBUILD_DELAY_MS = 500;

/** 重建账本路径：`<root>/.hub/goal-rebuild-ledger.json`。 */
export function goalRebuildLedgerPath(ctx) {
  return join(hostRoot(ctx), '.hub', 'goal-rebuild-ledger.json');
}

/** 最近一次重建扫描的状态（进程内，供诊断读）。 */
export const goalRebuildState = { last: null };

/**
 * 这个 goal 视图是不是「轮次已用满」该重建的状态。
 *
 * 判据（刻意保守，见文件头 ①②）：
 *  - `complete` → false（已交付，绝不动）；
 *  - `blocked` → 只有 `blockedReason.code === 'round-limit'` 才 true（模型报的阻塞不动）；
 *  - `active` / `paused` 且 `roundsStarted >= maxGoalRounds` → true（resume 必被核心拒绝）；
 *  - 其余 phase → false。
 * @param {object|undefined|null} view `ctx.goals.get(agent)` 的返回值。
 * @returns {boolean}
 */
export function isRoundLimitExhausted(view) {
  if (!view || typeof view !== 'object') return false;
  const phase = String(view.phase || '');
  if (phase === 'blocked') {
    const code = view.blockedReason && typeof view.blockedReason === 'object'
      ? String(view.blockedReason.code || '') : '';
    return code === GOAL_ROUND_LIMIT_CODE;
  }
  if (phase !== 'active' && phase !== 'paused') return false;
  const started = Number(view.roundsStarted) || 0;
  const max = Number(view.maxGoalRounds) || 0;
  return max > 0 && started >= max;
}

/** 重建后的 objective：原目标原样保留，后面附一段进度/续接说明。 */
export function buildRebuiltObjective(view, chain = 0) {
  const base = String((view && view.objective) || '').trim();
  const started = Number(view && view.roundsStarted) || 0;
  const max = Number(view && view.maxGoalRounds) || 0;
  const note = `（goal 自动重建 #${chain + 1}：上一轮次预算 ${started}/${max} 已用满，`
    + '系统已删除旧 goal 并按上面的原目标重建了一个新 goal。'
    + '此前各轮的成果与证据都在本会话历史里——先只读核对现状，已完成的部分不要重做。）';
  return base ? `${base}\n\n${note}` : note;
}

/**
 * 纯判定：给定当前 goal 视图 + 账本条目，下一步该做什么（不碰任何服务，便于单测）。
 * @param {object} view `goals.get(agent)`
 * @param {object|undefined} entry 账本里这个会话的条目
 * @param {{now?:number,maxChain?:number,minIntervalMs?:number}} [opts]
 * @returns {{action:'skip'|'give-up'|'rebuild', reason:string, chain?:number, objective?:string, maxGoalRounds?:number, waitMs?:number}}
 */
export function planGoalRebuild(view, entry, opts = {}) {
  const now = Number(opts.now) || Date.now();
  const maxChain = Number.isSafeInteger(opts.maxChain) && opts.maxChain > 0 ? opts.maxChain : GOAL_REBUILD_MAX_CHAIN;
  const minIntervalMs = Number.isFinite(opts.minIntervalMs) && opts.minIntervalMs >= 0 ? opts.minIntervalMs : GOAL_REBUILD_MIN_INTERVAL_MS;
  if (!isRoundLimitExhausted(view)) return { action: 'skip', reason: 'not-exhausted' };
  const prev = entry && typeof entry === 'object' ? entry : undefined;
  // 「同一条链」= 当前 goal 就是上次重建出来的那个；换了 id 说明人工介入过 → 计数归零
  const sameChain = prev !== undefined && String(prev.lastGoalId || '') === String(view.id || '');
  if (prev !== undefined && prev.gaveUp === true && sameChain) {
    return { action: 'give-up', reason: 'gave-up-earlier', chain: Number(prev.chain) || 0 };
  }
  const chain = sameChain ? Number(prev.chain) || 0 : 0;
  if (chain >= maxChain) return { action: 'give-up', reason: `chain-limit-${maxChain}`, chain };
  const lastAt = sameChain ? Number(prev.lastAt) || 0 : 0;
  if (lastAt > 0 && now - lastAt < minIntervalMs) {
    return { action: 'skip', reason: 'backoff', chain, waitMs: minIntervalMs - (now - lastAt) };
  }
  const maxGoalRounds = Number(view.maxGoalRounds) || 0;
  return {
    action: 'rebuild',
    reason: String(view.blockedReason && view.blockedReason.code || 'rounds-exhausted'),
    chain,
    objective: buildRebuiltObjective(view, chain),
    ...maxGoalRounds > 0 ? { maxGoalRounds } : {},
  };
}

/** 账本读写：坏文件当空账本（与 routing/头像同纪律：读失败不写回）。 */
function loadLedger(file) {
  const read = readJsonForWrite(file);
  return read.ok ? read.value : {};
}

/** 审计日志：追加 `.hub/goal-rebuild.log`（落盘失败不影响重建本身）。 */
export function recordGoalRebuild(ctx, payload) {
  const entry = { at: new Date().toISOString(), ...payload };
  goalRebuildState.last = entry;
  try {
    const logFile = join(hostRoot(ctx), '.hub', 'goal-rebuild.log');
    try { mkdirSync(dirname(logFile), { recursive: true }); } catch { /* 已存在 */ }
    appendFileSync(logFile, `${JSON.stringify(entry)}\n`, 'utf8');
  } catch { /* 落盘失败不影响重建本身 */ }
}

/**
 * 扫一遍 live agent，把「轮次用满」的 goal 删掉重建。
 *
 * @param {object} ctx Cordis 上下文（需要 `goals` + `agents`）
 * @param {{only?:string, now?:number, maxChain?:number, minIntervalMs?:number,
 *          ledger?:object, ledgerPath?:string, persist?:boolean, audit?:boolean}} [opts]
 *        only 只处理这一个会话 id（精确匹配）；ledger 可直接注入账本（单测用，配合 persist:false）
 * @returns {Promise<{seen:number,rebuilt:Array,skippedItems:string[],failed:string[],skipped?:string}>}
 */
export async function rebuildExhaustedGoals(ctx, opts = {}) {
  const log = (...args) => console.log('[hub-core] goal-rebuild:', ...args);
  const goals = ctx.get('goals');
  const agents = ctx.get('agents');
  if (!goals || typeof goals.get !== 'function' || typeof goals.clear !== 'function' || typeof goals.create !== 'function') {
    return { skipped: 'goals-unavailable', seen: 0, rebuilt: [], skippedItems: [], failed: [] };
  }
  if (!agents || typeof agents.list !== 'function') {
    return { skipped: 'agents-unavailable', seen: 0, rebuilt: [], skippedItems: [], failed: [] };
  }
  const only = String(opts.only || '');
  const now = Number(opts.now) || Date.now();
  const persist = opts.persist !== false;
  const ledgerPath = opts.ledgerPath || goalRebuildLedgerPath(ctx);
  const ledger = opts.ledger && typeof opts.ledger === 'object' ? opts.ledger : loadLedger(ledgerPath);
  const rebuilt = [];
  const skippedItems = [];
  const failed = [];
  let seen = 0;
  let dirty = false;

  for (const agent of agents.list()) {
    const id = String((agent && agent.id) || '');
    if (!id) continue;
    if (only && id !== only) continue;
    let view;
    try { view = goals.get(agent); } catch (error) {
      failed.push(`${id.slice(-8)}:get-failed(${String((error && error.message) || error).slice(0, 40)})`);
      continue;
    }
    if (!view) continue;
    seen += 1;
    // 正在跑的 agent 不重建：很可能正处在「打满后写收尾消息」的那一轮，半路换 goal 会让
    // 它手里的 update_goal 拿到 GOAL_STALE_REVISION。留给下一拍扫描（或下次启动）。
    if (opts.force !== true && String((agent && agent.status) || '') === 'running') {
      skippedItems.push(`${id.slice(-8)}:running`);
      continue;
    }
    const entry = ledger[id];
    const plan = planGoalRebuild(view, entry, { now, maxChain: opts.maxChain, minIntervalMs: opts.minIntervalMs });
    if (plan.action === 'skip') {
      if (plan.reason !== 'not-exhausted') skippedItems.push(`${id.slice(-8)}:${plan.reason}`);
      continue;
    }
    if (plan.action === 'give-up') {
      // 只在第一次放弃时写标记，避免每个事件都落盘
      if (!entry || entry.gaveUp !== true || String(entry.lastGoalId || '') !== String(view.id || '')) {
        ledger[id] = {
          ...(entry && String(entry.lastGoalId || '') === String(view.id || '') ? entry : {}),
          chain: plan.chain,
          lastGoalId: view.id,
          gotLimitAt: now,
          gaveUp: true,
        };
        dirty = true;
      }
      skippedItems.push(`${id.slice(-8)}:give-up[${plan.reason}]`);
      log(`give up on ${id.slice(-8)} goal ${view.id} (${plan.reason}); left for a human`);
      continue;
    }
    // —— 真正重建：先 clear 旧 goal（留 tombstone），再 create 新 goal ——
    try {
      goals.clear(agent, { id: view.id, revision: view.revision });
    } catch (error) {
      failed.push(`${id.slice(-8)}:clear-failed(${String((error && error.message) || error).slice(0, 60)})`);
      continue;
    }
    let created;
    try {
      created = goals.create(agent, {
        objective: plan.objective,
        ...plan.maxGoalRounds ? { maxGoalRounds: plan.maxGoalRounds } : {},
      });
    } catch (error) {
      failed.push(`${id.slice(-8)}:create-failed(${String((error && error.message) || error).slice(0, 60)})`);
      continue;
    }
    const newId = String((created && created.id) || '');
    ledger[id] = {
      chain: plan.chain + 1,
      lastGoalId: newId,
      lastAt: now,
      fromGoalId: view.id,
      fromRounds: `${Number(view.roundsStarted) || 0}/${Number(view.maxGoalRounds) || 0}`,
    };
    dirty = true;
    const record = {
      sessionId: id,
      from: view.id,
      to: newId,
      chain: plan.chain + 1,
      rounds: `${Number(view.roundsStarted) || 0}/${Number(view.maxGoalRounds) || 0}`,
      phase: created && created.phase,
      activation: created && created.activation,
    };
    rebuilt.push(record);
    log(`rebuilt ${id.slice(-8)}: ${view.id} → ${newId} `
      + `(rounds ${record.rounds}, phase=${record.phase}, activation=${record.activation}, chain=${record.chain})`);
  }

  if (dirty && persist) {
    try { writeJsonAtomic(ledgerPath, ledger); } catch (error) {
      log('ledger write failed:', String((error && error.message) || error));
    }
  }
  if (rebuilt.length > 0 || failed.length > 0) {
    if (opts.audit !== false) {
      recordGoalRebuild(ctx, {
        rebuilt: rebuilt.map((r) => `${r.sessionId.slice(-8)}:${r.from}→${r.to}`),
        skipped: skippedItems.length,
        failed,
      });
    }
  }
  return { seen, rebuilt, skippedItems, failed };
}

/** ctx → 是否已注册 session/event 监听（多拍启动扫描要幂等）。 */
const exhaustedWatching = new WeakSet();

/**
 * 注册「轮次打满」的即时监听：核心驱动一落 `round-limit` 阻塞，就重建这个会话的 goal。
 *
 * 为什么用 `session/event` 而不是 `goal/changed`：`goal/change` 是持久日志里的权威事件
 * （`agent.session.append('goal/change', change)`），重启后也能从事件流判出来，且和
 * 核心 goal 服务自己重建 activation 用的是同一条事件。
 *
 * @param {object} ctx Cordis 上下文
 * @param {{ledgerPath?:string, ledger?:object, persist?:boolean, audit?:boolean,
 *          maxChain?:number, minIntervalMs?:number}} [opts] 透传给 rebuildExhaustedGoals（单测用）
 */
export function watchExhaustedGoals(ctx, opts = {}) {
  if (exhaustedWatching.has(ctx)) return;
  exhaustedWatching.add(ctx);
  const timers = new Map(); // sessionId -> timer（同一会话串行，防并发重建）
  ctx.on('session/event', (session, event) => {
    try {
      if (!event || event.type !== 'goal/change') return;
      const data = event.data || {};
      if (data.operation !== 'block') return;
      const reason = data.goal && data.goal.blockedReason;
      if (!reason || String(reason.code || '') !== GOAL_ROUND_LIMIT_CODE) return;
      const id = String((session && session.id) || '');
      if (!id || timers.has(id)) return;
      const timer = setTimeout(() => {
        timers.delete(id);
        rebuildExhaustedGoals(ctx, { ...opts, only: id }).catch((error) => {
          console.log('[hub-core] goal-rebuild:', 'watch failed:', String((error && error.message) || error));
        });
      }, GOAL_REBUILD_DELAY_MS);
      if (typeof timer.unref === 'function') timer.unref();
      timers.set(id, timer);
    } catch (error) {
      console.log('[hub-core] goal-rebuild:', 'event handler failed:', String((error && error.message) || error));
    }
  });
}
