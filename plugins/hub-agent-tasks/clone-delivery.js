/**
 * Taskline delivery routing for clone conversations.
 *
 * 2026-12-28 user rule: messages sent to a clone go straight into that clone's
 * conversation as steer input; never open a queue-triage clone for it.
 * Regular persistent member lines keep the existing triage behavior.
 *
 * Clone titles follow the Hub convention `<项目> · <成员>｜<标签>`.
 */

/** True for a clone/fork/task-line title (anything carrying the `｜` suffix). */
export function isCloneTitle(title) {
  return typeof title === 'string' && title.includes('｜');
}

/**
 * Resolve the mode handed to `planDelivery` for `taskline_prompt`.
 *
 * - clone + omitted mode  -> steer
 * - clone + mode=triage   -> steer (triage is meaningless for clones)
 * - clone + explicit queue/interrupt/steer -> honoured as requested
 * - ordinary member line  -> omitted mode stays triage when enabled
 * - triage disabled       -> omitted mode stays queue (old fallback)
 *
 * @returns {{mode:string,targetIsClone:boolean,cloneSteer:boolean,note:string}}
 */
export function resolveTasklineDeliveryMode({
  targetTitle, requestedMode, triageEnabled = true,
} = {}) {
  const clone = isCloneTitle(targetTitle);
  const requested = String(requestedMode || '').trim().toLowerCase();
  if (!triageEnabled) {
    return { mode: requested || 'queue', targetIsClone: clone, cloneSteer: false, note: '' };
  }
  if (clone && (!requested || requested === 'triage')) {
    return {
      mode: 'steer',
      targetIsClone: true,
      cloneSteer: true,
      note: requested === 'triage'
        ? '目标是分身，不需要分诊：本条直接 steer 进它的对话'
        : '目标是分身：本条直接 steer 进它的对话，不另开分诊分身',
    };
  }
  return { mode: requested || 'triage', targetIsClone: clone, cloneSteer: false, note: '' };
}
