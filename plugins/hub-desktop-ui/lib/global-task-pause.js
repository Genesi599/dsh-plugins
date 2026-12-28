/**
 * Global pause gate for DSH agents.
 *
 * DSH has no process-wide "pause all agents" switch. Its `agent/pre-step` hook,
 * however, runs before every model request and may wait for a Promise. We park
 * every agent there while paused, then resolve those same Promises on continue:
 * the original turns resume without cancelling tools, discarding inbox items,
 * adding prompts to the transcript, or changing goals.
 *
 * The current in-flight model call / tool batch is deliberately allowed to
 * reach its next step boundary first. A pause is therefore not an abort; the
 * `held` vs `running` counters in the status route show when agents have
 * actually parked.
 *
 * Paused intent is persisted so an automatic/accidental Host restart does not
 * thaw work behind the user's back. The new Host parks every new model step
 * until "continue" is pressed; hub-desktop-ui's startup resume sweep is skipped
 * while paused and is run again when continue is pressed.
 */
import {
  appendFileSync,
  existsSync,
  mkdirSync,
  readFileSync,
  renameSync,
  writeFileSync,
} from 'node:fs';
import { dirname } from 'node:path';

export function createGlobalTaskPause(options = {}) {
  const stateFile = options.stateFile ? String(options.stateFile) : '';
  const auditFile = stateFile
    ? (options.auditFile ? String(options.auditFile) : stateFile.replace(/\.json$/i, '') + '.audit.jsonl')
    : '';
  const bootId = String(options.bootId || `${Date.now()}-${Math.random().toString(36).slice(2)}`);
  const now = typeof options.now === 'function' ? options.now : Date.now;
  const logger = typeof options.log === 'function'
    ? options.log
    : (line) => { try { console.log(`[hub-task-pause] ${line}`); } catch { /* logging is best-effort */ } };

  let paused = false;
  let since = 0;
  let changedAt = 0;
  let restoredFromPreviousBoot = false;
  let holdSeq = 0;
  const held = new Map(); // token -> { sessionId, step, since, release, abort }

  function snapshot() {
    return {
      paused,
      since: paused ? since : 0,
      changedAt,
      held: held.size,
      heldAgents: [...held.values()].map((entry) => ({
        sessionId: entry.sessionId,
        step: entry.step,
        since: entry.since,
      })),
    };
  }

  function audit(record) {
    if (!auditFile) return;
    try {
      mkdirSync(dirname(auditFile), { recursive: true });
      appendFileSync(auditFile, JSON.stringify({ at: now(), bootId, pid: process.pid, ...record }) + '\n', 'utf8');
    } catch (error) {
      logger(`audit write failed: ${String((error && error.message) || error)}`);
    }
  }

  function persist() {
    if (!stateFile) return;
    try {
      mkdirSync(dirname(stateFile), { recursive: true });
      const tmp = `${stateFile}.${process.pid}.tmp`;
      writeFileSync(tmp, JSON.stringify({
        version: 1,
        paused,
        since: paused ? since : 0,
        changedAt,
        bootId,
        pid: process.pid,
      }, null, 2) + '\n', 'utf8');
      renameSync(tmp, stateFile);
    } catch (error) {
      // A read-only disk must not make the in-memory pause ineffective.
      logger(`state persist failed: ${String((error && error.message) || error)}`);
    }
  }

  // Restore intent written by a previous Host. Only the boolean intent survives;
  // Promise waiters and agent identities belong to the process that created them.
  if (stateFile && existsSync(stateFile)) {
    try {
      const saved = JSON.parse(readFileSync(stateFile, 'utf8'));
      if (saved && saved.paused === true) {
        paused = true;
        since = Number.isFinite(Number(saved.since)) && Number(saved.since) > 0 ? Number(saved.since) : now();
        changedAt = Number.isFinite(Number(saved.changedAt)) && Number(saved.changedAt) > 0 ? Number(saved.changedAt) : since;
        restoredFromPreviousBoot = String(saved.bootId || '') !== bootId;
        logger(`restored paused intent from ${restoredFromPreviousBoot ? 'previous boot' : 'current boot'}`);
        audit({ event: 'restored', paused: true, previousBootId: String(saved.bootId || ''), fromPreviousBoot: restoredFromPreviousBoot });
      }
    } catch (error) {
      // Corrupt state is never permission to freeze agents. Fail open, loudly.
      logger(`state read failed; starting unpaused: ${String((error && error.message) || error)}`);
    }
  }
  if (stateFile) persist();

  /** True while the gate should hold model steps. */
  function isPaused() {
    return paused;
  }

  /**
   * Arm the gate. Idempotent. Agents already parked stay parked.
   * @param {{source?: string}} [meta]
   */
  function pause(meta = {}) {
    if (paused) return { changed: false, ...snapshot() };
    const t = now();
    paused = true;
    since = t;
    changedAt = t;
    restoredFromPreviousBoot = false;
    persist();
    audit({ event: 'pause', source: String(meta.source || ''), paused: true, held: held.size });
    logger(`paused by ${String(meta.source || 'unknown')}`);
    return { changed: true, ...snapshot() };
  }

  /**
   * Disarm and release every parked step. The returned Promises of `enter()`
   * settle asynchronously; `snapshot().held` is already zero.
   * @param {{source?: string}} [meta]
   */
  function resume(meta = {}) {
    if (!paused) return { changed: false, released: 0, restoredFromPreviousBoot: false, ...snapshot() };
    const previousSince = since;
    const restored = restoredFromPreviousBoot;
    const waiting = [...held.values()];
    paused = false;
    since = 0;
    changedAt = now();
    restoredFromPreviousBoot = false;
    held.clear();
    // Persist before releasing so a crash racing the wake-up cannot bring back
    // a paused file after the user already chose to continue.
    persist();
    for (const entry of waiting) {
      try { entry.release(); } catch { /* one broken waiter must not strand the rest */ }
    }
    audit({
      event: 'resume', source: String(meta.source || ''), paused: false, released: waiting.length,
      previousSince, restoredFromPreviousBoot: restored,
    });
    logger(`resumed by ${String(meta.source || 'unknown')}; released=${waiting.length}`);
    return { changed: true, released: waiting.length, restoredFromPreviousBoot: restored, ...snapshot() };
  }

  /**
   * Wait here before `next()` when paused. Resolves `{held:false,aborted:false}`
   * immediately when open, or `{held:true,aborted:false|true}` after release or
   * signal abort. Never rejects: callers decide how to handle an aborted step.
   */
  function enter(agent, signal, step) {
    if (!paused) return Promise.resolve({ held: false, aborted: false });
    if (signal && signal.aborted) return Promise.resolve({ held: false, aborted: true });
    const token = ++holdSeq;
    return new Promise((resolve) => {
      const finish = (aborted) => {
        if (signal) signal.removeEventListener('abort', onAbort);
        resolve({ held: true, aborted });
      };
      const onAbort = () => {
        if (!held.delete(token)) return;
        finish(true);
      };
      held.set(token, {
        sessionId: String((agent && agent.id) || ''),
        step: step === undefined ? null : step,
        since: now(),
        release: () => finish(false),
        abort: onAbort,
      });
      if (signal) signal.addEventListener('abort', onAbort, { once: true });
    });
  }

  /** Release waiters without clearing paused intent (used when the plugin unloads). */
  function dispose() {
    const waiting = [...held.values()];
    for (const entry of waiting) {
      try { entry.abort(); } catch { /* ignore */ }
    }
    held.clear();
    if (waiting.length) logger(`disposed; released waiters without closing gate persisted=${paused}`);
    audit({ event: 'dispose', paused, released: waiting.length });
  }

  return { isPaused, pause, resume, enter, snapshot, dispose, bootId };
}

/**
 * Install the gate in a Cordis host. Kept separate from the pure controller so
 * the pause/hold/resume lifecycle is testable without booting DSH.
 */
export function registerGlobalTaskPause(ctx, options = {}) {
  const controller = options.controller || createGlobalTaskPause(options);
  ctx.on('agent/pre-step', async ({ agent, signal, step }, next) => {
    // Registering with { prepend: true } makes this run before the Hub's own
    // context-injection hooks; no injection work happens while parked.
    await controller.enter(agent, signal, step);
    return next();
  }, { prepend: true });
  if (typeof ctx.effect === 'function') ctx.effect(() => () => controller.dispose());
  else if (typeof ctx.on === 'function') ctx.on('dispose', () => controller.dispose());
  return controller;
}
