/**
 * 会话标题解析（纯函数，无副作用、不依赖任何 DSH service）。
 *
 * 标题约定：`<项目> · <成员>`，分身再加 `｜<标签>`，例如
 *   `应用开发 · DSH工程师`
 *   `应用开发 · DSH工程师｜queue分诊-211152`
 *
 * 这是 AI-Agent-Hub 系列插件的公共约定，2026-11-09 从 hub-desktop-ui/index.js 抽出来，
 * 供 project-room / agent-tasks / queue-triage 等包共用，避免每个包各写一份解析。
 */

/** 分诊分身标题里固定带的标签（`｜queue分诊-<HHmmss>`）。 */
export const QUEUE_TRIAGE_TAG = 'queue分诊';

/** 从标题取项目名（`<项目> · <成员>` → `<项目>`）；取不到返回空串。 */
export function projectOfSessionTitle(title) {
  const text = String(title || '').trim();
  const at = text.lastIndexOf(' · ');
  return at > 0 ? text.slice(0, at).trim() : '';
}

/** 从「<项目> · <成员>」标题取成员名（取不到返回空串）。 */
export function agentNameOfTitle(title) {
  const text = String(title || '').trim();
  const at = text.lastIndexOf(' · ');
  if (at <= 0) return '';
  return text.slice(at + 3).trim();
}

/** 该标题是不是一个 queue 分诊分身。 */
export function isQueueTriageTitle(title) {
  return typeof title === 'string' && title.includes(`｜${QUEUE_TRIAGE_TAG}`);
}

/** 从分诊分身的交接文本里读【分诊结论】A/B/C（读不到返回空串）。 */
export function triageDecisionOf(text) {
  if (typeof text !== 'string' || !text) return '';
  const m = /【\s*分诊结论\s*】\s*([ABC])/.exec(text) || /分诊结论[^\n]{0,10}?([ABC])\b/.exec(text);
  return m ? m[1] : '';
}

/** 分身名（`<成员>｜<标签>`）的 base 部分；无 `｜` 时返回原名。 */
export function cloneBaseOf(name) {
  return String(name || '').split('｜')[0].trim();
}

/** 分身名里的标签部分；无 `｜` 时返回空串。 */
export function cloneLabelOf(name) {
  const parts = String(name || '').split('｜');
  return parts.length > 1 ? parts.slice(1).join('｜').trim() : '';
}
