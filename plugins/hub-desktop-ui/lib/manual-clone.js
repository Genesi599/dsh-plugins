/**
 * 用户手动创建的分身（从侧栏右键 →「创建分身…」真 fork 出来的会话）的标记与摘要工具。
 *
 * 2026-12-22 用户令：
 * - 手动创建的分身只每轮给本体一份分析摘要，不要让本体回收——用户会手动回收；
 * - 本体自动创建的分身（taskline_create / 分诊等）依然自动回收。
 *
 * 标记由 project-room 的 `/project-room/fork` 写入 `<hostRoot>/.hub/manual-clones.json`：
 *   { "<子会话 id>": { title, parentSessionId, createdAt, via } }
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

export function manualClonesPath(root) {
  return join(root, '.hub', 'manual-clones.json');
}

/** 读手动分身标记表（缺失/坏文件返回 {}，永不抛）。 */
export function readManualClones(root) {
  try {
    const file = manualClonesPath(root);
    if (!existsSync(file)) return {};
    const parsed = JSON.parse(readFileSync(file, 'utf8'));
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

/** 取某个会话 id 的手动分身标记；兼容 `session-<uuid>` 与裸 uuid 两种写法。找不到返回 null。 */
export function manualCloneOf(root, sessionId) {
  const sid = String(sessionId || '').trim();
  if (!sid) return null;
  const map = readManualClones(root);
  if (map[sid]) return map[sid];
  const bare = sid.replace(/^session-/, '');
  if (bare && map[bare]) return map[bare];
  const prefixed = `session-${bare}`;
  if (map[prefixed]) return map[prefixed];
  return null;
}

/**
 * 从会话事件里取「最后一条有正文的 assistant 回复」作为本轮分析摘要。
 * 与克隆守卫的交接判定不同：这里每轮都要能区分「是不是新一轮」——signature 带 assistant 消息计数与最后一条事件序号。
 */
export function manualCloneRoundSummary(events) {
  let lastText = '';
  let lastKey = '';
  let count = 0;
  for (const event of Array.isArray(events) ? events : []) {
    if (!event || event.type !== 'assistant/message') continue;
    count += 1;
    const parts = ((event.data || {}).message || {}).content;
    const text = (Array.isArray(parts) ? parts : [])
      .filter((part) => part && part.type === 'text' && typeof part.text === 'string')
      .map((part) => part.text)
      .join('')
      .trim();
    if (!text) continue;
    lastText = text;
    lastKey = String(event.seq !== undefined ? event.seq : (event.key !== undefined ? event.key : count));
  }
  return {
    text: lastText,
    signature: lastText ? `${count}:${lastKey}:${lastText.length}` : '',
  };
}

/** 给本体看的每轮分析摘要（截取要点，≤500 字）。明确提示：不要回收。 */
export function manualCloneAnalysisText(title, rawText) {
  const compact = String(rawText || '').replace(/\s+/g, ' ').trim();
  const brief = compact.length > 500 ? `${compact.slice(0, 500)}…` : compact;
  return [
    `【手动分身 · 每轮分析摘要（自动转发）】你的分身「${title}」本轮已结束。`,
    brief || '（本轮没有文字回复）',
    '——这是用户手动创建的分身：仅供你阅知进展，不要回收它（不要调用 taskline_archive），用户会手动回收。',
  ].join('\n');
}
