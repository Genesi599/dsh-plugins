/**
 * 换壳（会话轮转）提交阶段：cron 迁移 + 换后核对（2026-12-18，台账 232）。
 *
 * 背景：轮转原来只改 tasks.json（memberSessions / 任务线 sessionIds）并归档旧壳，没有处理
 * DSH 定时任务（~/.dsh/storages/schedule.json，经 ctx.get('schedule') 服务读写）。
 * 2026-12-16 日程管家的两条工时守卫 cron 就在换壳后丢了；旧壳归档后按旧 sessionId 投递会被拒
 * （schedule/target-archived），而任务列表里看起来只是「没这条」——完全静默。
 *
 * 这里把「检查」做成轮转事务的一部分，而不是事后清单：
 *   1) migrateSchedulesForShell：把 status != ended 且 target.kind=session、target.sessionId=oldId
 *      的定时任务逐条 edit 改投 newId（带 expectedUpdatedAt，冲突即失败不硬覆盖）。
 *   2) verifyRotationCommit：换完后读回真实产物核对四项——
 *        registration：tasks.json 的 memberSessions[member]===newId，且没有任何任务线再引用 oldId；
 *        schedule：所有原指向 oldId 的定时任务现在都指向 newId，且旧目标清零；
 *        archive：registry.archivedSessionIds 含 oldId；
 *        handoff：交接文件存在且非空，且 controller.prompt 明确成功（handoffSent===true）。
 *   3) rollbackSchedulesForShell：事务失败时把已迁移的定时任务改回，供 runtime 统一回滚。
 * 任一项不通过 → runtime 抛错、审计记 failed（不是 rotated），并回滚任务线/定时任务/归档。
 */
import { existsSync, readFileSync, statSync } from 'node:fs';

function normalizeSid(value) {
  const raw = String(value ?? '').trim();
  if (!raw) return '';
  return raw.startsWith('session-') ? raw : `session-${raw}`;
}

function clone(value) {
  return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
}

/** 一条定时任务当前是否仍会投给该壳：未结束（active/paused）且 target 是指定 session。 */
export function scheduleTargetsShell(entry, shellId) {
  const sid = normalizeSid(shellId);
  return !!(entry && entry.status !== 'ended' && entry.target && entry.target.kind === 'session'
    && normalizeSid(entry.target.sessionId) === sid);
}

/** 从 catalog 选出本次需要迁移的条目。ended 的不动；new/new_once 不是指向旧壳投递，不动。 */
export function selectSchedulesForShell(catalog, oldId) {
  return (Array.isArray(catalog) ? catalog : []).filter((entry) => scheduleTargetsShell(entry, oldId));
}

function assertScheduleService(schedule) {
  if (!schedule || typeof schedule.catalog !== 'function' || typeof schedule.edit !== 'function') {
    throw new Error('schedule service unavailable: cannot migrate/verify cron targets');
  }
}

/**
 * 把旧壳名下的 active/paused 定时任务改投新壳。返回实际迁移的 [{id,title,oldUpdatedAt,newUpdatedAt}]。
 * 任何一条失败都抛错（调用方负责回滚已迁移的条目）。
 */
export async function migrateSchedulesForShell(schedule, { oldId, newId } = {}) {
  assertScheduleService(schedule);
  const oldNorm = normalizeSid(oldId);
  const newNorm = normalizeSid(newId);
  if (!oldNorm || !newNorm) throw new Error('migrateSchedulesForShell: oldId/newId required');
  if (oldNorm === newNorm) throw new Error('migrateSchedulesForShell: oldId === newId');
  const before = await schedule.catalog();
  if (!Array.isArray(before)) throw new Error('schedule.catalog() did not return an array');
  const candidates = selectSchedulesForShell(before, oldNorm);
  const migrated = [];
  try {
    for (const entry of candidates) {
      const request = {
        id: entry.id,
        action: 'update',
        patch: { target: { kind: 'session', sessionId: newNorm } },
      };
      if (entry.updatedAt) request.expectedUpdatedAt = entry.updatedAt;
      const res = await schedule.edit(request);
      if (!res || res.id !== entry.id || res.status === 'ended'
        || !(res.target && res.target.kind === 'session' && normalizeSid(res.target.sessionId) === newNorm)) {
        const why = res && res.code ? res.code : JSON.stringify(res);
        throw new Error(`schedule retarget failed for ${entry.id}: ${why}`);
      }
      migrated.push({
        id: entry.id,
        title: entry.title || res.title || '',
        oldUpdatedAt: entry.updatedAt || null,
        newUpdatedAt: res.updatedAt || null,
      });
    }
  } catch (error) {
    // 中途失败：本函数自己把已改投的条目改回去，再把回滚结果挂在 error 上给调用方记账。
    let rollback = { ok: true, restored: [], errors: [] };
    if (migrated.length) {
      try { rollback = await rollbackSchedulesForShell(schedule, { migrated, oldId: oldNorm, newId: newNorm }); }
      catch (e) { rollback = { ok: false, restored: [], errors: [String((e && e.message) || e)] }; }
    }
    error.migrationRollback = rollback;
    error.migrationMigrated = migrated.map((item) => item.id);
    throw error;
  }
  return migrated;
}

/** 事务回滚：把 migrateSchedulesForShell 实际改过的定时任务改回 oldId。 */
export async function rollbackSchedulesForShell(schedule, { migrated, oldId, newId } = {}) {
  if (!Array.isArray(migrated) || migrated.length === 0) return { ok: true, restored: [], errors: [] };
  assertScheduleService(schedule);
  const oldNorm = normalizeSid(oldId);
  const newNorm = normalizeSid(newId);
  const restored = [];
  const errors = [];
  let catalog;
  try { catalog = await schedule.catalog(); } catch (error) {
    return { ok: false, restored, errors: [`catalog: ${String((error && error.message) || error)}`] };
  }
  for (const item of migrated) {
    const cur = (Array.isArray(catalog) ? catalog : []).find((entry) => entry.id === item.id);
    if (!cur || cur.status === 'ended') { errors.push(`${item.id}: missing or ended`); continue; }
    if (cur.target && cur.target.kind === 'session' && normalizeSid(cur.target.sessionId) === oldNorm) {
      restored.push(item.id);
      continue;
    }
    if (!(cur.target && cur.target.kind === 'session' && normalizeSid(cur.target.sessionId) === newNorm)) {
      errors.push(`${item.id}: unexpected current target`);
      continue;
    }
    try {
      const request = { id: item.id, action: 'update', patch: { target: { kind: 'session', sessionId: oldNorm } } };
      if (cur.updatedAt) request.expectedUpdatedAt = cur.updatedAt;
      const res = await schedule.edit(request);
      if (res && res.id === item.id && res.target && res.target.kind === 'session'
        && normalizeSid(res.target.sessionId) === oldNorm) {
        restored.push(item.id);
      } else errors.push(`${item.id}: restore rejected (${res && res.code ? res.code : 'unexpected result'})`);
    } catch (error) {
      errors.push(`${item.id}: ${String((error && error.message) || error)}`);
    }
  }
  return { ok: errors.length === 0, restored, errors };
}

/**
 * 换壳提交后的只读核对（读磁盘/registry/schedule 服务真实状态）。返回 {ok, checks}。
 * 任何检查内部异常都折成该项 ok:false（不会吞成已通过）。
 */
export async function verifyRotationCommit({
  taskFile, member, oldId, newId, handoffFile, handoffSent, registry, schedule, migrated = [],
} = {}) {
  const oldNorm = normalizeSid(oldId);
  const newNorm = normalizeSid(newId);
  const checks = {};

  // ① 登记名 / 任务线绑定：直接重读 tasks.json，不信任内存里的 next。
  try {
    const raw = JSON.parse(readFileSync(taskFile, 'utf8'));
    const bound = raw && raw.memberSessions ? normalizeSid(raw.memberSessions[member]) : '';
    const tasks = raw && Array.isArray(raw.tasks) ? raw.tasks : [];
    const staleOldRefTasks = [];
    const memberTasksMissingNew = [];
    for (let i = 0; i < tasks.length; i += 1) {
      const task = tasks[i];
      if (!task || typeof task !== 'object') continue;
      const label = String(task.id || task.title || `#${i}`);
      const ids = Array.isArray(task.sessionIds) ? task.sessionIds.map(normalizeSid) : [];
      if (ids.includes(oldNorm)) staleOldRefTasks.push(label);
      const members = Array.isArray(task.members) ? task.members.map(String) : [];
      if (members.includes(member) && !ids.includes(newNorm)) memberTasksMissingNew.push(label);
    }
    checks.registration = {
      ok: bound === newNorm && staleOldRefTasks.length === 0 && memberTasksMissingNew.length === 0,
      memberSessionsValue: bound || null,
      expectedMemberSession: newNorm,
      staleOldRefTasks,
      memberTasksMissingNew,
    };
  } catch (error) {
    checks.registration = { ok: false, error: String((error && error.message) || error) };
  }

  // ② cron / 定时任务：目标必须已经全部改投新壳，旧目标清零，实际迁移过的条目不能丢。
  try {
    assertScheduleService(schedule);
    const after = await schedule.catalog();
    if (!Array.isArray(after)) throw new Error('schedule.catalog() did not return an array');
    const oldRemaining = selectSchedulesForShell(after, oldNorm).map((entry) => entry.id);
    const lostAfterMigration = (Array.isArray(migrated) ? migrated : [])
      .filter((item) => !after.some((entry) => entry.id === item.id && scheduleTargetsShell(entry, newNorm)))
      .map((item) => item.id);
    const nowOnNew = after.filter((entry) => scheduleTargetsShell(entry, newNorm)).map((entry) => entry.id);
    checks.schedule = {
      ok: oldRemaining.length === 0 && lostAfterMigration.length === 0,
      migratedCount: Array.isArray(migrated) ? migrated.length : 0,
      migratedIds: (Array.isArray(migrated) ? migrated : []).map((item) => item.id),
      nowOnNew,
      oldTargetsRemaining: oldRemaining,
      lostAfterMigration,
    };
  } catch (error) {
    checks.schedule = { ok: false, error: String((error && error.message) || error) };
  }

  // ③ 归档：旧壳必须真实进入 archived 集合。
  try {
    const archived = registry && registry.archivedSessionIds ? new Set([...registry.archivedSessionIds].map(normalizeSid)) : new Set();
    checks.archive = { ok: archived.has(oldNorm), oldSessionArchived: archived.has(oldNorm) };
  } catch (error) {
    checks.archive = { ok: false, error: String((error && error.message) || error) };
  }

  // ④ 交接：文件落盘且非空，并且投递给新壳的 prompt 明确成功。
  try {
    const exists = !!(handoffFile && existsSync(handoffFile));
    const bytes = exists ? statSync(handoffFile).size : 0;
    checks.handoff = {
      ok: handoffSent === true && exists && bytes > 0,
      sent: handoffSent === true,
      file: handoffFile || '',
      exists,
      bytes,
    };
  } catch (error) {
    checks.handoff = { ok: false, sent: handoffSent === true, error: String((error && error.message) || error) };
  }

  return { ok: Object.values(checks).every((item) => item && item.ok === true), checks };
}

/** 把核对结果压缩成一行失败原因（写进 audit.failed / Error.message）。 */
export function summarizeFailedChecks(verification) {
  const checks = verification && verification.checks ? verification.checks : {};
  return Object.entries(checks).filter(([, value]) => !(value && value.ok === true)).map(([name, value]) => {
    if (value && value.error) return `${name}: ${value.error}`;
    if (name === 'schedule') {
      return `schedule: oldTargetsRemaining=${JSON.stringify(value.oldTargetsRemaining || [])} lostAfterMigration=${JSON.stringify(value.lostAfterMigration || [])}`;
    }
    if (name === 'registration') {
      return `registration: memberSessions=${value.memberSessionsValue} staleOldRefTasks=${JSON.stringify(value.staleOldRefTasks || [])} memberTasksMissingNew=${JSON.stringify(value.memberTasksMissingNew || [])}`;
    }
    if (name === 'handoff') return `handoff: sent=${value.sent} exists=${value.exists} bytes=${value.bytes}`;
    return `${name}: ok=false`;
  }).join('; ');
}
