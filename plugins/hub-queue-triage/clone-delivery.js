/**
 * Clone detection for inbound-message handling in queue triage.
 *
 * 2026-12-28 user rule: a message addressed to a clone belongs in that clone's
 * conversation, never in a new queue-triage clone. `queue分诊-*` agents are the
 * triage machinery itself and are excluded.
 */

/** True only for ordinary clone/fork/task-line titles, excluding queue-triage clones. */
export function isCloneConversationTitle(title) {
  const text = String(title || '');
  return text.includes('｜') && !text.includes('｜queue分诊');
}

/**
 * Whether an inbound message should be actively removed from the target's
 * normal queue and re-sent as direct steer input.
 *
 * Agent messages already enter through `controller.prompt(mode:'steer')`
 * (agent_message defaults to steer), so they are left on that native path.
 * Human messages arrive as queued input and need the direct-steer handoff.
 */
export function shouldSteerCloneMessage({ title, fromAgent = false } = {}) {
  return isCloneConversationTitle(title) && !fromAgent;
}
