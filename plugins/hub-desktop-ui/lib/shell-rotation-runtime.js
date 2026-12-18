/**
 * 自动换壳运行时（2026-12-16 用户令：真正的提前换壳，不是提醒）。
 *
 * 触发：
 *  1) 每个 live agent 的 agent/turn-stopping 后（等状态回到 idle）检查；
 *  2) 每 20s 扫一遍 idle 的 live agent（覆盖重启后已在内存里、已过阈值的老会话）；
 *  3) 启动 2.5s 后扫一遍 tasks.json 的 memberSessions（冷会话也能轮转，不先把它读进内存）；
 *     冷扫只处理最近 2 小时内写过的会话，且每次启动最多轮转一个，避免连续重启。
 * 动作（在一个事务式流程里）：
 *   摘录旧壳最后几条助手正文 → controller.create 新空白会话 → rename 成「项目 · 成员」
 *   → rebindTaskFile 改 tasks.json（带备份、原子写）→ archiveSession 旧壳（stopActivity）
 *   → 把交接摘要写进 .hub/shell-handoffs/ 并 controller.prompt 投给新壳
 *   → （仅当显式配置 shellSwitchAutoRestart:true）调看门狗 scheduleDesktopRestart() 重启释放旧壳堆。
 * 2026-12-16 晚：自动重启默认关闭。原因见下：换壳本身不会闪退，用户看到的「DSH 老是闪退」
 * 是看门狗每几分钟关掉并重开桌面端；先止血为默认只换壳不重启，需要释放整进程堆时由用户手动重启。
 * 审计：.hub/shell-rotations.jsonl 每次 start / rotated / restart-schedule / release-skipped / failed。
 */
import {
  appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync,
  renameSync, statSync, writeFileSync,
} from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { zstdDecompressSync } from 'node:zlib';
import { compactSessionEvents } from 'dsh-hub-core';
import { rebindTaskFile } from 'dsh-agent-tasks';
import { scheduleDesktopRestart } from 'dsh-desktop-watchdog';
import {
  shellRotationConfig, parsePersistentMemberTitle, evaluateShellRotation, buildRotationHandoff,
} from './shell-rotation.js';
import {
  migrateSchedulesForShell, rollbackSchedulesForShell, verifyRotationCommit, summarizeFailedChecks,
} from './shell-rotation-postcheck.js';

function normalizeSid(value) {
  const raw = String(value || '').trim();
  if (!raw) return '';
  return raw.startsWith('session-') ? raw : `session-${raw}`;
}

function messageText(message) {
  const content = message && Array.isArray(message.content) ? message.content : [];
  return content.filter((b) => b && b.type === 'text' && typeof b.text === 'string').map((b) => b.text).join('\n').trim();
}

function lastAssistantTextsFromCompact(events) {
  const out = [];
  for (const event of events || []) {
    if (!event || event.type !== 'assistant/message') continue;
    const text = messageText(event.data && event.data.message ? event.data.message : null);
    if (text) out.push(text);
  }
  return out.slice(-3);
}

export function registerAutoShellRotation(ctx, options = {}) {
  const {
    config = {}, hostRoot, titleOf, defaultPreset = 'cordis',
    // 测试可注入：不真的排定桌面重启；生产默认用看门狗。
    scheduleRestart = scheduleDesktopRestart,
    homeDir = homedir(),
  } = options;
  if (typeof hostRoot !== 'function' || typeof titleOf !== 'function') {
    console.warn('[hub-desktop-ui] auto shell rotation disabled: missing hostRoot/titleOf');
    return { stop() {} };
  }
  const cfg = shellRotationConfig(config);
  const scanMs = Math.max(5000, Number(config.shellSwitchScanMs) || 15000);
  const startupDelayMs = Math.max(500, Number(config.shellSwitchStartupDelayMs) || 2500);
  const HOME = homeDir;
  const rootDir = hostRoot(ctx);
  const auditFile = join(rootDir, '.hub', 'shell-rotations.jsonl');
  const metricsCache = new Map();
  const pending = new Map();
  const inFlight = new Set();
  const failedAt = new Map();
  const timers = new Set();
  let stopped = false;
  let coldScanDone = false;
  let coldScanRunning = false;
  let coldRetryAttempts = 0;

  const log = (phase, payload = {}) => {
    try {
      mkdirSync(dirname(auditFile), { recursive: true });
      appendFileSync(auditFile, `${JSON.stringify({ at: new Date().toISOString(), phase, ...payload })}\n`, 'utf8');
    } catch { /* 审计写失败不影响进程内流程 */ }
  };
  const later = (fn, ms) => {
    const t = setTimeout(() => { timers.delete(t); if (!stopped) fn(); }, Math.max(0, ms));
    if (typeof t.unref === 'function') t.unref();
    timers.add(t);
    return t;
  };
  const sleep = (ms) => new Promise((resolve) => { const t = setTimeout(resolve, Math.max(0, ms)); if (typeof t.unref === 'function') t.unref(); });
  // sessionController 由另一个插件异步注册。启动早期如果同步扫磁盘几十秒，会阻塞事件循环，
  // 让服务迟迟注册不上（2026-12-16 实测冷扫 5 次全报 create/rename unavailable）。
  const controllerReady = () => {
    try {
      const c = ctx.get('sessionController');
      return !!(c && typeof c.create === 'function' && typeof c.rename === 'function');
    } catch { return false; }
  };
  const waitForController = async (maxMs = 20000) => {
    const deadline = Date.now() + Math.max(0, Number(maxMs) || 0);
    while (!stopped) {
      if (controllerReady()) return true;
      if (Date.now() >= deadline) return false;
      await sleep(200);
    }
    return false;
  };
  // schedule 服务同样是异步注册的；换壳提交阶段必须拿到它才能迁移并核对定时任务。
  const waitForSchedule = async (maxMs = 20000) => {
    const deadline = Date.now() + Math.max(0, Number(maxMs) || 0);
    while (!stopped) {
      let service;
      try { service = ctx.get('schedule'); } catch { service = undefined; }
      if (service && typeof service.catalog === 'function' && typeof service.edit === 'function') return service;
      if (Date.now() >= deadline) return null;
      await sleep(200);
    }
    return null;
  };

  function locateSessionFile(sid) {
    try {
      const root = join(HOME, '.dsh', 'sessions');
      for (const ws of readdirSync(root)) {
        const candidate = join(root, ws, sid, 'session.v4.jsonl.zstd');
        if (existsSync(candidate)) return candidate;
      }
    } catch { /* ignore */ }
    return '';
  }

  function readMetrics(sid) {
    const file = locateSessionFile(sid);
    if (!file) return null;
    let stat;
    try { stat = statSync(file); } catch { return null; }
    let turns = 0;
    try {
      const pc = join(HOME, '.dsh', 'storages', 'session_projcache', 'sessions', `${sid}.json`);
      const rows = JSON.parse(readFileSync(pc, 'utf8')).record.rows;
      turns = Number(rows && rows.sessionStats && rows.sessionStats.val && rows.sessionStats.val.turns) || 0;
    } catch { /* 没有就 0 */ }
    const cached = metricsCache.get(sid);
    let decompressedBytes = 0;
    if (cached && cached.size === stat.size && cached.mtimeMs === stat.mtimeMs) {
      decompressedBytes = cached.decompressedBytes;
    } else {
      // 小日志（<4MB 且 <300 轮）不可能命中 64MB 解压阈值，用保守估算避免每轮解压。
      if (stat.size >= 4 * 1024 * 1024 || turns >= 300) {
        try { decompressedBytes = zstdDecompressSync(readFileSync(file)).length; } catch { decompressedBytes = Math.round(stat.size * 6.3); }
      } else {
        decompressedBytes = Math.round(stat.size * 6.3);
      }
      metricsCache.set(sid, { size: stat.size, mtimeMs: stat.mtimeMs, decompressedBytes });
    }
    return {
      turns, compressedBytes: stat.size, decompressedBytes,
      hostHeapUsedBytes: process.memoryUsage().heapUsed, mtimeMs: stat.mtimeMs, file,
    };
  }

  function isBound(root, parsed, sid) {
    try {
      const raw = JSON.parse(readFileSync(join(root, '.hub', 'projects', parsed.project, 'tasks.json'), 'utf8'));
      const bound = raw && raw.memberSessions ? normalizeSid(raw.memberSessions[parsed.member]) : '';
      return bound === normalizeSid(sid);
    } catch { return false; }
  }

  async function recentAssistantTexts(job) {
    // 1) live：用本进程已经持有的会话事件（不再解压）。
    try {
      if (job.agent && job.agent.session) {
        const live = job.agent.session.events;
        const rawEvents = Array.isArray(live) ? [...live] : [];
        if (rawEvents.length) {
          const compacted = compactSessionEvents(rawEvents);
          const texts = lastAssistantTextsFromCompact(compacted.events);
          if (texts.length) return texts;
        }
      }
    } catch { /* 回退磁盘 */ }
    // 2) 冷：直接读压缩日志→解压→只解析事件，不经过 sessionController.inspect（避免恢复 Agent）。
    try {
      const file = locateSessionFile(job.oldId);
      if (!file) return [];
      const text = zstdDecompressSync(readFileSync(file)).toString('utf8');
      const events = [];
      for (const line of text.split('\n')) {
        if (!line) continue;
        try { events.push(JSON.parse(line)); } catch { /* 半行/非 JSON 忽略 */ }
      }
      return lastAssistantTextsFromCompact(compactSessionEvents(events).events);
    } catch { return []; }
  }

  async function performRotation(job) {
    const { oldId, parsed, metrics, evaluation, trigger } = job;
    const waitMs = Math.max(0, Number(config.shellSwitchControllerWaitMs) || 20000);
    if (!(await waitForController(trigger === 'startup-scan' ? waitMs : Math.min(waitMs, 5000)))) {
      throw new Error('sessionController.create/rename unavailable');
    }
    const controller = ctx.get('sessionController');
    const registry = ctx.get('workspaceRegistry');
    if (!controller || typeof controller.create !== 'function' || typeof controller.rename !== 'function') {
      throw new Error('sessionController.create/rename unavailable');
    }
    const root = hostRoot(ctx);
    const taskFile = join(root, '.hub', 'projects', parsed.project, 'tasks.json');
    const rawText = readFileSync(taskFile, 'utf8');
    const raw = JSON.parse(rawText);
    const bound = raw && raw.memberSessions ? normalizeSid(raw.memberSessions[parsed.member]) : '';
    if (bound !== normalizeSid(oldId)) throw new Error(`memberSessions[${parsed.member}] 已指向 ${bound || '(空)'}，不是旧壳 ${oldId}，放弃以免重复换壳`);
    const archivedSet = registry && registry.archivedSessionIds ? new Set([...registry.archivedSessionIds].map(String)) : new Set();
    if (archivedSet.has(oldId)) throw new Error('旧壳已在归档集合');

    // schedule 服务不到场就不能核 cron：此时不创建新壳、不归档旧壳（留给下一拍重试）。
    const schedule = await waitForSchedule(trigger === 'startup-scan' ? waitMs : Math.min(waitMs, 5000));
    if (!schedule) throw new Error('schedule service unavailable: cannot migrate/verify cron targets');

    const recent = await recentAssistantTexts(job);
    const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\..*/, '');
    const created = await controller.create({ cwd: root, agentPreset: String(defaultPreset || 'cordis') });
    const newId = normalizeSid(created && created.sessionId);
    if (!newId) throw new Error('controller.create 未返回 sessionId');
    let tasksUpdated = false;
    let migratedSchedules = [];
    let oldArchived = false;
    try {
      await controller.rename({ sessionId: newId, title: parsed.title });
      // cron 改投先于归档旧壳：schedule 对 archived target 的投递会被拒（schedule/target-archived）。
      migratedSchedules = await migrateSchedulesForShell(schedule, { oldId, newId });
      const res = rebindTaskFile(raw, { member: parsed.member, newSession: newId, oldSession: oldId });
      if (!res.ok) throw new Error(`rebindTaskFile: ${res.error}`);
      writeFileSync(`${taskFile}.bak-shell-rotate-${stamp}`, rawText);
      const tmp = `${taskFile}.shell-rotate.${process.pid}.tmp`;
      writeFileSync(tmp, `${JSON.stringify(res.next, null, 2)}\n`, 'utf8');
      renameSync(tmp, taskFile);
      tasksUpdated = true;
      if (!registry || typeof registry.archiveSession !== 'function') throw new Error('workspaceRegistry.archiveSession unavailable');
      await registry.archiveSession(oldId, { stopActivity: true });
      oldArchived = true;
      const handoff = buildRotationHandoff({
        project: parsed.project, member: parsed.member, oldSession: oldId, newSession: newId,
        reasons: evaluation.reasons, recentAssistantTexts: recent,
      });
      const handoffDir = join(root, '.hub', 'shell-handoffs');
      mkdirSync(handoffDir, { recursive: true });
      const handoffFile = join(handoffDir, `rotate-${stamp}-${oldId.slice(-8)}-to-${newId.slice(-8)}.md`);
      writeFileSync(handoffFile, `${handoff}\n`, 'utf8');
      let handoffSent = false;
      let handoffError = '';
      try {
        await controller.prompt({
          requestId: `hub-shell-rotate-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          sessionId: newId,
          mode: 'queue',
          content: [{ type: 'text', text: handoff }],
        }, new AbortController().signal);
        handoffSent = true;
      } catch (error) { handoffError = String((error && error.message) || error); }
      // 换完立刻核对真实产物（不是信任上面的调用返回值）：登记名/任务线、cron 全在、归档、交接已发。
      const postcheck = await verifyRotationCommit({
        taskFile, member: parsed.member, oldId, newId, handoffFile, handoffSent, registry, schedule, migrated: migratedSchedules,
      });
      const result = {
        ok: true, verified: postcheck.ok, trigger, project: parsed.project, member: parsed.member, oldId, newId, title: parsed.title,
        archived: true, tasksUpdated, handoffFile, handoffSent, handoffError,
        migratedScheduleIds: migratedSchedules.map((item) => item.id), postcheck: postcheck.checks,
        metrics: evaluation.metrics, reasons: evaluation.reasons, handoffChars: handoff.length,
      };
      if (!postcheck.ok) {
        const error = new Error(`rotation post-check failed: ${summarizeFailedChecks(postcheck)}`);
        error.verification = postcheck;
        throw error;
      }
      log('rotated', result);
      return result;
    } catch (error) {
      // 换壳半途失败或换后核对不过：回滚 tasks.json / 已迁移 cron / 旧壳归档 / 新壳，绝不留半换状态。
      const rollback = { tasksRestored: false, schedules: null, oldUnarchived: false, newArchived: false };
      if (tasksUpdated) { try { writeFileSync(taskFile, rawText, 'utf8'); rollback.tasksRestored = true; } catch (e) { rollback.tasksError = String((e && e.message) || e); } }
      if (migratedSchedules.length) {
        try { rollback.schedules = await rollbackSchedulesForShell(schedule, { migrated: migratedSchedules, oldId, newId }); }
        catch (e) { rollback.schedules = { ok: false, restored: [], errors: [String((e && e.message) || e)] }; }
      }
      if (oldArchived && registry && typeof registry.unarchiveSession === 'function') {
        try { await registry.unarchiveSession(oldId); rollback.oldUnarchived = true; } catch (e) { rollback.unarchiveError = String((e && e.message) || e); }
      }
      try { if (registry && typeof registry.archiveSession === 'function') { await registry.archiveSession(newId, { stopActivity: true }); rollback.newArchived = true; } } catch (e) { rollback.archiveNewError = String((e && e.message) || e); }
      error.rollback = rollback;
      log('rollback', {
        oldId, newId, error: String((error && error.message) || error), ...rollback,
        ...(error && error.migrationRollback ? { migrationRollback: error.migrationRollback, migrationMigrated: error.migrationMigrated } : {}),
      });
      throw error;
    }
  }

  function scheduleReleaseRestart(oldId, newId) {
    // 2026-12-16 晚：默认不再自动杀进程重启。之前默认自动重启 + 堆触发形成连锁：
    // 重启后自动续跑把其他大会话拉回 → 堆再次 >3000MB → 又轮到某个 ≥120 轮的会话 → 又重启。
    // 用户体感就是 DSH 反复闪退。自动重启改为显式 opt-in；默认只完成换壳/归档/交接，
    // 旧进程的堆留到用户自然重启时释放。
    if (config.shellSwitchAutoRestart !== true) {
      log('release-skipped', { oldId, newId, reason: 'auto-restart-disabled-by-default; restart manually to release heap' });
      return;
    }
    let attempts = 0;
    const attempt = () => {
      let result;
      try { result = scheduleRestart(); } catch (error) { result = `error:${String((error && error.message) || error)}`; }
      log('restart-schedule', { oldId, newId, result: String(result), attempt: attempts + 1 });
      if (result === 'debounced' && attempts < 4) {
        attempts += 1;
        later(attempt, 28000);
      }
    };
    later(attempt, 3000);
  }

  async function runJob(job) {
    if (stopped || inFlight.has(job.oldId)) return null;
    if (job.agent && job.agent.status !== 'idle') return null;
    inFlight.add(job.oldId);
    log('start', {
      trigger: job.trigger, oldId: job.oldId, title: job.title, reasons: job.evaluation.reasons,
      metrics: job.evaluation.metrics, live: Boolean(job.agent),
    });
    try {
      const result = await performRotation(job);
      failedAt.delete(job.oldId);
      scheduleReleaseRestart(job.oldId, result.newId);
      return result;
    } catch (error) {
      failedAt.set(job.oldId, Date.now());
      log('failed', {
        trigger: job.trigger, oldId: job.oldId, error: String((error && error.message) || error),
        ...(error && error.verification ? { postcheck: error.verification.checks } : {}),
        ...(error && error.rollback ? { rollback: error.rollback } : {}),
        ...(error && error.migrationRollback ? { migrationRollback: error.migrationRollback } : {}),
      });
      console.warn(`[hub-desktop-ui] auto shell rotation failed for ${job.oldId}: ${String((error && error.message) || error)}`);
      return { ok: false, error: String((error && error.message) || error) };
    } finally {
      inFlight.delete(job.oldId);
      pending.delete(job.oldId);
    }
  }

  function inspectAgent(agent, trigger) {
    try {
      if (!agent || agent.id === undefined || agent.id === null) return;
      if (agent.status !== 'idle') return;
      const sid = normalizeSid(agent.id);
      if (!sid || inFlight.has(sid) || pending.has(sid)) return;
      const failedTs = failedAt.get(sid);
      if (failedTs && Date.now() - failedTs < 60000) return;
      const header = agent.session && agent.session.header;
      if (header && (header.origin === 'subagent' || header.parentSession)) return;
      const title = String(titleOf(ctx, agent) || '');
      const parsed = parsePersistentMemberTitle(title);
      if (!parsed) return;
      const root = hostRoot(ctx);
      if (!isBound(root, parsed, sid)) return;
      const metrics = readMetrics(sid);
      if (!metrics) return;
      const evaluation = evaluateShellRotation(metrics, cfg);
      if (!evaluation.due) return;
      pending.set(sid, { oldId: sid, parsed, title, metrics, evaluation, trigger, agent });
      later(() => { void runJob(pending.get(sid) || { oldId: sid, agent, trigger }); }, trigger === 'turn-stopping' ? 1200 : 300);
    } catch (error) {
      console.warn(`[hub-desktop-ui] shell rotation check failed: ${String((error && error.message) || error)}`);
    }
  }

  function scanLive(trigger) {
    let registry;
    try { registry = ctx.get('agents'); } catch { return; }
    if (!registry || typeof registry.list !== 'function') return;
    let list = [];
    try { list = registry.list(); } catch { return; }
    for (const agent of list) inspectAgent(agent, trigger);
  }

  async function coldStartupScan() {
    if (stopped || coldScanDone || coldScanRunning) return;
    coldScanRunning = true;
    try {
      const waitMs = Math.max(0, Number(config.shellSwitchControllerWaitMs) || 20000);
      if (!(await waitForController(waitMs))) {
        if (stopped) return;
        // 服务还没就绪不算轮转失败：不写 failed，稍后重试（有限次）。
        coldRetryAttempts += 1;
        log('cold-deferred', { reason: 'sessionController.create/rename unavailable', attempt: coldRetryAttempts });
        if (coldRetryAttempts <= 6) later(() => { void coldStartupScan(); }, 10000);
        return;
      }
      coldScanDone = true;
      const root = hostRoot(ctx);
      const projectsDir = join(root, '.hub', 'projects');
      let registry;
      try { registry = ctx.get('workspaceRegistry'); } catch { /* ignore */ }
      const archived = registry && registry.archivedSessionIds ? new Set([...registry.archivedSessionIds].map(String)) : new Set();
      let dirs = [];
      try { dirs = readdirSync(projectsDir, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name); } catch { return; }
      for (const project of dirs) {
        if (stopped) return;
        const file = join(projectsDir, project, 'tasks.json');
        let raw;
        try { raw = JSON.parse(readFileSync(file, 'utf8')); } catch { continue; }
        const members = raw && raw.memberSessions && typeof raw.memberSessions === 'object' ? raw.memberSessions : {};
        for (const [member, rawSid] of Object.entries(members)) {
          if (stopped) return;
          // 逐个成员让出事件循环：解压大日志是同步 CPU 活，不能让启动扫描把服务注册/IDE 探针饿死。
          await sleep(0);
          const oldId = normalizeSid(rawSid);
          if (!oldId || archived.has(oldId) || inFlight.has(oldId) || pending.has(oldId)) continue;
          const parsed = parsePersistentMemberTitle(`${project} · ${member}`);
          if (!parsed) continue;
          const metrics = readMetrics(oldId);
          if (!metrics) continue;
          // 冷扫只处理最近 2 小时还活动过的壳，避免翻动历史旧账。
          if (!(metrics.mtimeMs >= Date.now() - 2 * 60 * 60 * 1000)) continue;
          const evaluation = evaluateShellRotation(metrics, cfg);
          if (!evaluation.due) continue;
          const job = { oldId, parsed, title: parsed.title, metrics, evaluation, trigger: 'startup-scan', agent: null };
          pending.set(oldId, job);
          log('cold-candidate', { oldId, title: parsed.title, reasons: evaluation.reasons, metrics: evaluation.metrics });
          const result = await runJob(job);
          if (result && result.ok) return; // 每次启动最多主动轮转一个；随后看门狗重启释放旧壳
        }
      }
    } finally {
      coldScanRunning = false;
    }
  }

  ctx.on('agent/turn-stopping', ({ agent }) => {
    if (stopped) return;
    // 此刻投影/状态可能仍是 running；稍等它真正 idle 再判定，不阻塞本轮收尾。
    later(() => inspectAgent(agent, 'turn-stopping'), 1400);
  });
  ctx.effect(() => {
    const t = later(() => { void coldStartupScan(); }, startupDelayMs);
    const iv = setInterval(() => { if (!stopped) scanLive('periodic-scan'); }, scanMs);
    if (typeof iv.unref === 'function') iv.unref();
    return () => {
      stopped = true;
      clearInterval(iv);
      for (const timer of timers) clearTimeout(timer);
      timers.clear();
    };
  });
  console.log(`[hub-desktop-ui] auto shell rotation armed: turns≤${cfg.turns}, decompressed≥${cfg.decompressedMB}MB, compressed≥${cfg.compressedMB}MB, heapTrigger=${cfg.heapUsedMB > 0 ? `≥${cfg.heapUsedMB}MB (turns≥${cfg.heapMinTurns})` : 'off'}, autoRestart=${config.shellSwitchAutoRestart === true}, scan=${scanMs}ms`);
  return {
    config: cfg,
    stop() { stopped = true; for (const timer of timers) clearTimeout(timer); timers.clear(); },
    // 供测试/手工诊断调用
    inspectAgent,
    readMetrics,
    runJob,
  };
}
