/**
 * 续跑：DSH 重启后把被中断的会话接着做下去。
 *
 * 2026-11-10 第 7 批从 hub-desktop-ui 搬出（原 L1597 的 `resumeInterruptedSessions`，184 行）。
 * 只依赖 `ctx` 的 service（sessionController / sessionQuery / sessions / agents /
 * workspaceRegistry）与 node 内置；其余依赖都已在 core 内部。
 *
 * 两条踩过坑的关键设计（搬过来时原样保留）：
 *  ① **候选来源优先扫磁盘会话日志**，不依赖 `controller.list()` 的可见性。2026-10-21 实测：
 *     `list()` 只回 2 条、被掐断的会话连扫写名单都进不去，导致续跑永远空转。
 *     （`list()` 留在兜底路径，并处理它返回分页对象 {items|sessions} 的形态坑。）
 *  ② **用会话文件 mtime 判 24h**，不用目录 mtime —— 目录 mtime 只在创建/删除时变，
 *     老会话一直追加事件也不会刷新，用目录 mtime 会把 Yat2 这类老会话全漏掉。
 */
import { readdirSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

import { RESUME_MAX_PER_BOOT, readJsonForWrite, writeJsonAtomic } from './tasks.js';

import {
  RESUME_PROMPT,
  interruptedReasonDetailed,
  recordResumeSweep,
  resumeLedgerPath,
} from './runtime.js';
import { rebuildExhaustedGoals, watchExhaustedGoals } from './goal-rebuild.js';

/** 账本判定：上次续跑 >= 本次中断时间 → 这条中断已续过。 */
function shouldSkipResumeByLedger(ledgerAt, interruptedAt) {
  return typeof ledgerAt === 'number' && interruptedAt > 0 && ledgerAt >= interruptedAt;
}

/** 本进程里「刚被续跑扫唤醒、等 agent 建好后补一次 rearm」的会话 id（见 watchWokenSessions）。 */
const wakeRearmPending = new Set();

/** ctx → 是否已注册 agent/created 监听（多拍扫描重复调用要幂等）。 */
const wakeRearmWatching = new WeakSet();

/**
 * 登记「这个会话即将被本进程唤醒，agent 出现后要补一次 rearm」。
 * 只由 {@link resumeInterruptedSessions} 在投【续跑】前调用；测试也用它模拟唤醒。
 */
export function expectRearmAfterWake(sessionId) {
  const id = String(sessionId || '');
  if (id) wakeRearmPending.add(id);
}

/**
 * 注册「会话被唤醒后补 rearm」的监听（2026-11-11 修实测漏网）。
 *
 * **为什么需要**：`resumeInterruptedSessions` 是「先 rearm、再投【续跑】」，但后半段
 * `controller.prompt()` 打开冷会话时会新建 agent，而 DSH 的 `agent/created` 钩子会把目标
 * 重新 disarm（goal 服务：`ctx.on('agent/created', … setActivation(session, 'disarmed'))`）。
 * 于是**被这轮扫描自己唤醒的会话永远收不到 rearm**——2026-11-11 09:53 实测：
 * rearm 在 09:53:23.264 跑完，Cashew 会话 09:53:24.426 才 `session/end-seed` 建 agent，
 * 目标又变 disarmed，卡片显示 `Inactive Goal`，要等模型自己 get_goal→resume 才恢复。
 *
 * 这里在 agent 出现的**同一刻**补一次，且只对「本进程扫描唤醒过」的会话生效：
 * 用户自己点开的会话、fork 出来的会话都不在名单里，不会被它 rearm。
 */
export function watchWokenSessions(ctx) {
  if (wakeRearmWatching.has(ctx)) return;
  wakeRearmWatching.add(ctx);
  ctx.on('agent/created', ({ agent }) => {
    const id = agent && agent.session && agent.session.id;
    if (!id || !wakeRearmPending.has(id)) return;
    wakeRearmPending.delete(id);
    rearmDisarmedGoals(ctx, { only: String(id) }).catch((error) => {
      console.log('[hub-core] rearm:', 'after-wake failed:', String((error && error.message) || error));
    });
  });
}

/**
 * 重启后自动「重新武装」被 disarm 的目标（2026-11-11 用户令）。
 *
 * **为什么需要**：DSH 在每次 session resume/fork（含每次重启）时由 lifecycle owner
 * 调 `goals.disarm(agent)`——按 `goals` 服务原话是「Remove process-local continuation
 * authority … a later **human-authorized** resume records the new activation edge」。
 * 也就是设计上要求「人来点继续」。但我们的现实是重启极频繁（`dsh-restart.log` 累计 115 次），
 * 于是每个会话的目标每重启一次就变「等待继续」一次 → 用户感受是「goal 老是暂停、进度停住」。
 *
 * **本函数做的事**：只在**启动时**、只对 `phase==='active'` 且 `activation==='disarmed'`
 * 的目标调一次 `goals.resume()`。
 * 明确**不动**这三种：
 *  - `paused`：那是用户/agent 主动暂停的，重启不该替他恢复；
 *  - `blocked`：卡在具体阻塞上，盲目继续只会空转；
 *  - `complete`：已交付；服务端也不允许 resume（只能 create 新建）。
 * 轮次预算由 `goals.resume()` 自己按 `maxGoalRounds` 兜底，超预算会抛错，我们只记日志。
 *
 * 关掉：profile 里给 hub-desktop-ui 配 `config.autoRearmGoals: false`。
 */
export async function rearmDisarmedGoals(ctx, { only = '' } = {}) {
  const log = (...args) => console.log('[hub-core] rearm:', ...args);
  const goals = ctx.get('goals');
  const agents = ctx.get('agents');
  if (!goals || typeof goals.get !== 'function' || typeof goals.resume !== 'function') {
    return { skipped: 'goals-unavailable', rearmed: [], failed: [] };
  }
  if (!agents || typeof agents.list !== 'function') {
    return { skipped: 'agents-unavailable', rearmed: [], failed: [] };
  }
  const rearmed = [];
  const failed = [];
  let seen = 0;
  for (const agent of agents.list()) {
    const id = String((agent && agent.id) || '');
    if (!id) continue;
    if (only && id !== String(only)) continue;
    let view;
    try { view = goals.get(agent); } catch (error) {
      failed.push(`${id.slice(-8)}:get-failed(${String((error && error.message) || error).slice(0, 40)})`);
      continue;
    }
    if (!view) continue;
    seen += 1;
    if (view.phase !== 'active' || view.activation !== 'disarmed') continue;
    try {
      goals.resume(agent, { id: view.id, revision: view.revision });
      rearmed.push(id.slice(-8));
      log(`rearmed ${id.slice(-8)} (rounds ${view.roundsStarted}/${view.maxGoalRounds})`);
    } catch (error) {
      // 常见原因：轮次预算已用完；照实记，不重试
      failed.push(`${id.slice(-8)}:resume-failed(${String((error && error.message) || error).slice(0, 60)})`);
    }
  }
  if (seen > 0 || rearmed.length > 0) {
    log(`done. goals=${seen} rearmed=${rearmed.length} [${rearmed.join(', ')}] failed=${failed.length}`);
  }
  return { seen, rearmed, failed };
}

/**
 * 扫描被中断的会话并投递【续跑】。
 * @param {object} ctx  Cordis 上下文
 * @param {{force?:boolean, only?:string, max?:number, rearmGoals?:boolean, rebuildGoals?:boolean,
 *          rebuildMaxChain?:number}} opts
 *        force 可越过「运行中」限制（手动 resume_session 用；走 queue 不打断当前轮）
 *        rearmGoals 启动时先重新武装被 disarm 的目标（默认 true，见 rearmDisarmedGoals）
 *        rebuildGoals 轮次用满的 goal 自动删掉重建（默认 true，见 goal-rebuild.js）
 *        rebuildMaxChain 同一条链最多连续重建几次（默认 GOAL_REBUILD_MAX_CHAIN=3）
 */
export async function resumeInterruptedSessions(ctx, { force = false, only = '', max = RESUME_MAX_PER_BOOT, rearmGoals = true, rebuildGoals = true, rebuildMaxChain } = {}) {
  const log = (...args) => console.log('[hub-core] resume:', ...args);
  // 2026-11-11：先重新武装被 disarm 的目标，再投【续跑】——
  // 否则 agent 收到的续跑提示里目标还是「等待继续」，用户看到的就是进度停住。
  // 失败不影响续跑主流程（比如老版本 DSH 没有 goals 服务）。
  if (rearmGoals) {
    // 先补一遍：给「扫描开始时 agent 已经在的」会话（用户正开着的、上一拍唤醒的）rearm。
    try { await rearmDisarmedGoals(ctx, only ? { only } : {}); } catch (error) {
      log('rearm goals failed:', String((error && error.message) || error));
    }
    // 再挂监听：本拍唤醒的冷会话要等 agent 建好才有 goals 视图，那时补第二遍。
    try { watchWokenSessions(ctx); } catch (error) {
      log('watch woken sessions failed:', String((error && error.message) || error));
    }
    // 2026-11-11 用户令「轮次用满 13/13 就自动删掉重建 goal」：先补一遍现存「打满」的
    // （重启前就卡住的），再挂即时监听，覆盖运行中刚被打满的（见 goal-rebuild.js）。
    if (rebuildGoals) {
      const chainOpt = Number.isSafeInteger(rebuildMaxChain) && rebuildMaxChain > 0 ? { maxChain: rebuildMaxChain } : {};
      try {
        const rebuilt = await rebuildExhaustedGoals(ctx, { ...chainOpt, ...only ? { only } : {} });
        if (rebuilt.rebuilt.length > 0) {
          log(`goal rebuilt ${rebuilt.rebuilt.length}: `
            + rebuilt.rebuilt.map((r) => `${r.sessionId.slice(-8)}→${String(r.to).slice(-8)}`).join(', '));
        }
      } catch (error) {
        log('rebuild exhausted goals failed:', String((error && error.message) || error));
      }
      try { watchExhaustedGoals(ctx, chainOpt); } catch (error) {
        log('watch exhausted goals failed:', String((error && error.message) || error));
      }
    }
  }
  const controller = ctx.get('sessionController');
  const query = ctx.get('sessionQuery');
  const sessions = ctx.get('sessions');
  const agents = ctx.get('agents');
  const registry = ctx.get('workspaceRegistry');
  if (!controller || typeof controller.prompt !== 'function' || !query || typeof query.observeSession !== 'function') {
    log('skipped: sessionController/sessionQuery unavailable');
    recordResumeSweep(ctx, { resumed: [], skipped: ['services-unavailable'] });
    return { resumed: [], skipped: ['services-unavailable'] };
  }
  const archivedSet = new Set(
    registry && Array.isArray(registry.archivedSessionIds) ? registry.archivedSessionIds.map(String) : [],
  );
  let rows = [];
  // —— 候选来源：优先磁盘会话日志（不依赖 sessionController.list() 的可见性）——
  const diskIds = [];
  try {
    const root = join(homedir(), '.dsh', 'sessions');
    const DAY_MS0 = 24 * 60 * 60 * 1000;
    const cutoff = Date.now() - DAY_MS0;
    // 一次遍历收集 {id, dir}（原来按 id 二次 find 是 O(n²)，且会漏）
    const dirs = [];
    const walkWs = (dir, depth) => {
      let ents = [];
      try { ents = readdirSync(dir, { withFileTypes: true }); } catch { return; }
      for (const ent of ents) {
        if (!ent.isDirectory()) continue;
        const full = join(dir, ent.name);
        if (/^session-[0-9a-f-]{20,}$/i.test(ent.name)) { dirs.push({ id: ent.name, dir: full }); continue; }
        if (depth < 2) walkWs(full, depth + 1);
      }
    };
    walkWs(root, 0);
    // 关键：用**会话文件** mtime 判 24h
    const recent = [];
    for (const item of dirs) {
      diskIds.push(item.id);
      let mtime = 0;
      try {
        const file = join(item.dir, 'session.v4.jsonl.zstd');
        mtime = statSync(file).mtimeMs;
      } catch {
        try { mtime = statSync(item.dir).mtimeMs; } catch { continue; }
      }
      if (mtime >= cutoff) recent.push({ id: item.id, mtime });
    }
    recent.sort((a, b) => b.mtime - a.mtime);
    // 不截断：归档/运行中/账本/额度等廉价过滤都在 observeSession 之前。
    rows = recent.map((item) => ({ sessionId: item.id, mtime: item.mtime }));
    log(`candidates from disk: ${rows.length} (scanned ${diskIds.length})`);
  } catch (error) {
    log('disk scan failed:', String(error));
  }
  if (!Array.isArray(rows) || rows.length === 0) {
    try { rows = await controller.list(new AbortController().signal); } catch (error) {
      log('list failed:', String(error));
      recordResumeSweep(ctx, { resumed: [], skipped: ['list-failed'], error: String(error && error.message) });
      return { resumed: [], skipped: ['list-failed'] };
    }
    if (!Array.isArray(rows)) {
      // 与 preset-audit 同款坑：list 在非工具执行路径返回分页对象——items/sessions 解包
      const shape = rows && typeof rows === 'object'
        ? `object keys=[${Object.keys(rows).slice(0, 10).join(',')}]` : String(typeof rows);
      if (rows && Array.isArray(rows.items)) rows = rows.items;
      else if (rows && Array.isArray(rows.sessions)) rows = rows.sessions;
      else {
        recordResumeSweep(ctx, { resumed: [], skipped: ['bad-list-shape'], shape });
        return { resumed: [], skipped: ['bad-list-shape'] };
      }
    }
  }
  log(`candidates: ${rows.length}`);

  // 账本（读失败不写回，与头像/routing 同纪律）
  const ledgerFile = resumeLedgerPath(ctx);
  const ledgerRead = readJsonForWrite(ledgerFile);
  const ledger = ledgerRead.ok ? ledgerRead.value : {};
  const now = Date.now();
  const resumedThisBoot = new Set();
  const resumed = [];
  const skipped = [];

  for (const row of rows) {
    if (!row || !row.sessionId) continue;
    const id = String(row.sessionId);
    if (only && !id.includes(only) && !(row.projections && row.projections.values
      && String(row.projections.values.title || '').includes(only))) continue;
    // 归档/运行中/账本 先行过滤（最便宜）。force 可越过「运行中」：
    // 投递走 queue 模式，不会打断当前轮，只是让它本轮结束后接着做。
    if (archivedSet.has(id)) { skipped.push(`${id.slice(-8)}:archived`); continue; }
    const agent = agents && typeof agents.get === 'function' ? agents.get(id) : undefined;
    if (agent && agent.status === 'running' && !force) { skipped.push(`${id.slice(-8)}:running`); continue; }
    if (resumedThisBoot.has(id)) { skipped.push(`${id.slice(-8)}:already-this-boot`); continue; }
    const last = ledger[id];
    // 廉价预过滤：上次续跑之后会话文件没有再被写过 → 不可能有新中断，不必读事件尾
    const rowMtime = Number(row.mtime) || 0;
    if (!force && typeof last === 'number' && rowMtime > 0 && last >= rowMtime) {
      skipped.push(`${id.slice(-8)}:ledger-fresh`);
      continue;
    }
    if (resumed.length >= max) { skipped.push(`${id.slice(-8)}:over-limit`); continue; }

    // 读事件尾（observeSession 的 observation 是可释放资源，finally 里处置）
    let reason = '';
    let interruptedAt = 0;
    let title = '';
    let tailSig = '';
    let observation;
    try {
      observation = await query.observeSession(id, { projectionMode: 'none' });
      const header = observation && observation.header;
      if (header && typeof header.displayTitle === 'string') title = header.displayTitle;
      const events = [...(observation.events || [])];
      const verdict = interruptedReasonDetailed(events);
      reason = verdict.reason;
      interruptedAt = Number(verdict.interruptedAt) || 0;
      // 诊断：尾部事件签名（类型 + interrupted 标记 + message.stop），排查判据用
      tailSig = events.slice(-6).map((event) => {
        const data = (event && event.data) || {};
        const msg = data.message || {};
        const parts = [String((event && event.type) || '?')];
        if (data.interrupted === true) parts.push('*INT');
        if (msg.stop) parts.push(`stop=${msg.stop}`);
        if (data.source && data.source.kind) parts.push(`src=${data.source.kind}`);
        if (data.reason) {
          let r = data.reason;
          if (typeof r === 'object') { try { r = JSON.stringify(r); } catch { r = 'obj'; } }
          parts.push(`reason=${String(r).slice(0, 70)}`);
        }
        return parts.join('/');
      }).join(' ');
    } catch (error) {
      skipped.push(`${id.slice(-8)}:read-failed`);
      log(id, 'observe failed:', String(error));
      continue;
    } finally {
      try {
        const dispose = observation && (observation[Symbol.asyncDispose] || observation[Symbol.dispose]);
        if (typeof dispose === 'function') await dispose.call(observation);
      } catch { /* 释放失败不影响主流程 */ }
    }
    if (title && !title.includes(' · ')) { skipped.push(`${id.slice(-8)}:no-project-title`); continue; }
    if (!reason && !force) { skipped.push(`${id.slice(-8)}:complete[${tailSig}]`); continue; }
    // 账本精确判定：只有「上次续跑 >= 本次中断时间」才算这条中断已续过
    if (!force && shouldSkipResumeByLedger(last, interruptedAt)) {
      skipped.push(`${id.slice(-8)}:ledger-same-interruption`);
      continue;
    }

    try {
      // 投递前登记：prompt 会打开冷会话、新建 agent，而 agent/created 会把目标 disarm；
      // 监听器在那一刻补 rearm（见 watchWokenSessions）。
      if (rearmGoals) expectRearmAfterWake(id);
      await controller.prompt({
        requestId: `hub-resume-${now}-${id.slice(-6)}`,
        sessionId: id,
        mode: 'queue',
        content: [{ type: 'text', text: RESUME_PROMPT }],
      }, new AbortController().signal);
      ledger[id] = now;
      resumedThisBoot.add(id);
      resumed.push(`${id.slice(-8)}(${reason})`);
      log(`resumed ${id} (${reason}) title=${title}`);
    } catch (error) {
      if (rearmGoals) wakeRearmPending.delete(id);
      skipped.push(`${id.slice(-8)}:prompt-failed`);
      log(id, 'prompt failed:', String(error));
    }
  }

  if (resumed.length > 0 && ledgerRead.ok) {
    try { writeJsonAtomic(ledgerFile, ledger); } catch (error) { log('ledger write failed:', String(error)); }
  }
  log(`done. resumed=${resumed.length} [${resumed.join(', ')}] skipped=${skipped.length}`);
  recordResumeSweep(ctx, { resumed, skipped });
  return { resumed, skipped };
}
