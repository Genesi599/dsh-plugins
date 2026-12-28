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

  /** Append a structured event to the same audit stream (best-effort). */
  function note(event, data = {}) {
    audit({ event: String(event || 'note'), ...data });
  }

  return { isPaused, pause, resume, enter, snapshot, dispose, note, bootId };
}

/**
 * Turn the cooperative pre-step gate into an immediate, visible pause:
 *   pause:  cancel every agent that is running right now (keep its inbox) and
 *           remember it; the gate stops any new model step while paused.
 *   resume: reopen the gate first, then wake each cancelled live agent with a
 *           continuation message so it checks real tool/file state and picks up
 *           from the interruption instead of restarting the work.
 *
 * DSH has no native process-wide pause for ordinary turns, so cancelling the
 * active turn is the only way to stop an in-flight model/tool immediately.
 * Cancelled turns are recoverable: keepInbox preserves queued steering/followup
 * input, and the goal driver converts an externally cancelled active goal round
 * into a resumable paused goal that the continuation message re-arms.
 */
export function createGlobalTaskPauseRuntime(controller, options = {}) {
  if (!controller) throw new Error('global task pause runtime requires a controller');
  const logger = typeof options.log === 'function'
    ? options.log
    : (line) => { try { console.log(`[hub-task-pause-runtime] ${line}`); } catch { /* ignore */ } };
  const cancelled = new Map(); // sessionId -> { at }

  function liveAgents() {
    try {
      const list = typeof options.listAgents === 'function' ? options.listAgents() : [];
      return Array.isArray(list) ? list : [];
    } catch (error) {
      logger(`listAgents failed: ${String((error && error.message) || error)}`);
      return [];
    }
  }

  function findAgent(sessionId) {
    try {
      return typeof options.getAgent === 'function' ? options.getAgent(sessionId) : undefined;
    } catch (error) {
      logger(`getAgent failed: ${String((error && error.message) || error)}`);
      return undefined;
    }
  }

  /** Arm the gate and immediately interrupt all currently running agents. */
  function pause(meta = {}) {
    if (controller.isPaused()) return { changed: false, cancelled: [], ...controller.snapshot() };
    const armed = controller.pause(meta);
    const ids = [];
    for (const agent of liveAgents()) {
      const id = String((agent && agent.id) || '');
      if (!id || !agent || String(agent.status) !== 'running') continue;
      // Record before cancel: cancel can make status transition asynchronously.
      cancelled.set(id, { at: Date.now() });
      try {
        if (typeof agent.cancel !== 'function') throw new Error('agent.cancel unavailable');
        agent.cancel({ kind: 'hook', reason: 'hub-global-pause' }, { keepInbox: true });
        ids.push(id);
      } catch (error) {
        cancelled.delete(id);
        logger(`cancel failed for ${id}: ${String((error && error.message) || error)}`);
      }
    }
    logger(`immediate pause interrupted ${ids.length} running agent(s)`);
    if (typeof controller.note === 'function') {
      controller.note('interrupt-running', {
        source: String(meta.source || ''), cancelled: ids.length, sessionIds: ids,
      });
    }
    return { ...armed, changed: true, cancelled: ids };
  }

  /**
   * Disarm the gate, then wake every live agent interrupted by this pause.
   * The continuation message is never queued to a still-paused gate.
   */
  function resume(meta = {}) {
    const result = controller.resume(meta);
    const targets = [...cancelled.keys()];
    cancelled.clear();
    const continued = [];
    const failed = [];
    if (!result.changed) return { ...result, continued, failed };
    for (const id of targets) {
      const agent = findAgent(id);
      if (!agent || typeof agent.followup !== 'function') {
        failed.push(`${id}:unavailable`);
        continue;
      }
      try {
        const message = typeof options.buildMessage === 'function' ? options.buildMessage(id) : undefined;
        if (!message) throw new Error('continuation message unavailable');
        agent.followup(message);
        continued.push(id);
      } catch (error) {
        failed.push(`${id}:${String((error && error.message) || error)}`);
        logger(`continue failed for ${id}: ${String((error && error.message) || error)}`);
      }
    }
    logger(`resumed gate; sent continuation to ${continued.length} live agent(s), unavailable/failed=${failed.length}`);
    if (result.changed && typeof controller.note === 'function') {
      controller.note('continue-dispatch', {
        source: String(meta.source || ''), targets: targets.length, continued: continued.length,
        failed: failed.map((line) => String(line).slice(0, 200)),
      });
    }
    return { ...result, continued, failed };
  }

  /** Number of live agents interrupted by the current pause (waiting for continue). */
  function interruptedCount() {
    return cancelled.size;
  }

  /** Drop bookkeeping without waking (plugin unload); paused intent stays persisted. */
  function dispose() {
    cancelled.clear();
    controller.dispose();
  }

  return { pause, resume, dispose, interruptedCount, controller };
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
