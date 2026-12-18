/**
 * 换壳（rebind）：把某个成员绑定的会话从旧壳换成新壳。
 *
 * 背景（2026-12-12）：我们这套「agent」的身份就是 **sessionId** ——
 * `.hub/projects/<项目>/tasks.json` 的 `memberSessions[成员名] → sessionId`
 * 和每条任务线的 `sessionIds` 是唯一真源；成员状态面板、派活解析、群聊归属
 * 全部从这里查。**换会话 = 换 sessionId = 必须同步改这里**，否则：
 *   - 面板仍显示旧壳（甚至已归档旧壳的尾号，2026-12-12 实测踩过）
 *   - `taskline_prompt` 打到不存在的会话 → 报「找不到这个会话」
 *   - 任务线的 sessionIds 变成死链
 *
 * 本模块只做**纯数据变换**（不读写磁盘），方便单测；磁盘读写与归档在 index.js 里。
 */

/** 归一化 sessionId：接受 `session-<uuid>`、裸 `<uuid>`、带空白。 */
export function normalizeSessionId(value) {
  const raw = String(value ?? '').trim();
  if (!raw) return '';
  return raw.startsWith('session-') ? raw : `session-${raw}`;
}

/**
 * 在 tasks.json 的对象上执行换壳。
 *
 * @param {object} raw   tasks.json 的解析结果（{tasks:[...], memberSessions:{...}, ...}）
 * @param {object} opts
 * @param {string} opts.member      成员名（如「DSH工程师」）
 * @param {string} opts.newSession  新壳 sessionId（已归一化）
 * @param {string} [opts.oldSession] 旧壳 sessionId；省略时取 memberSessions[member]
 * @returns {{ok: boolean, error?: string, next?: object, report?: object}}
 */
export function rebindTaskFile(raw, opts = {}) {
  const member = String(opts.member ?? '').trim();
  const newSession = normalizeSessionId(opts.newSession);
  if (!member) return { ok: false, error: 'member 不能为空' };
  if (!newSession) return { ok: false, error: 'newSession 不能为空' };

  const src = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : null;
  if (!src) return { ok: false, error: 'tasks.json 结构不对（应为对象）' };

  // 深拷贝，避免调用方拿到半改状态
  const next = JSON.parse(JSON.stringify(src));
  const memberSessions = next.memberSessions && typeof next.memberSessions === 'object'
    && !Array.isArray(next.memberSessions) ? next.memberSessions : {};

  const oldSession = normalizeSessionId(opts.oldSession) || normalizeSessionId(memberSessions[member]);

  // 新壳若已绑给别的成员，拒绝（避免两个成员共用一个会话）
  for (const [name, value] of Object.entries(memberSessions)) {
    if (name !== member && normalizeSessionId(value) === newSession) {
      return { ok: false, error: `新壳 ${newSession} 已绑定在成员「${name}」上，先换掉它` };
    }
  }

  const changes = { memberSessionsUpdated: false, taskLines: [] };
  if (normalizeSessionId(memberSessions[member]) !== newSession) {
    memberSessions[member] = newSession;
    changes.memberSessionsUpdated = true;
  }
  if (Object.keys(memberSessions).length) next.memberSessions = memberSessions;

  const tasks = Array.isArray(next.tasks) ? next.tasks : [];
  for (let i = 0; i < tasks.length; i += 1) {
    const task = tasks[i];
    if (!task || typeof task !== 'object') continue;
    const members = Array.isArray(task.members) ? task.members.map(String) : [];
    if (!members.includes(member)) continue;
    const ids = Array.isArray(task.sessionIds) ? task.sessionIds.map(normalizeSessionId) : [];
    const id = String(task.id || task.title || `#${i}`);
    if (ids.includes(newSession)) continue; // 幂等
    const replaced = oldSession ? ids.indexOf(oldSession) : -1;
    if (replaced >= 0) ids[replaced] = newSession;
    else ids.push(newSession);
    task.sessionIds = ids;
    changes.taskLines.push({ id, replaced: replaced >= 0 });
  }

  return {
    ok: true,
    next,
    report: {
      member,
      oldSession: oldSession || null,
      newSession,
      memberSessionsUpdated: changes.memberSessionsUpdated,
      taskLines: changes.taskLines,
    },
  };
}

/**
 * 换壳前的一致性检查：新壳是否真实存在（由调用方传入可解析的会话集合）。
 * @param {{newSession: string, knownIds: string[]|Set<string>}} opts
 */
export function checkRebindTarget(opts = {}) {
  const newSession = normalizeSessionId(opts.newSession);
  const known = opts.knownIds instanceof Set ? opts.knownIds : new Set((opts.knownIds || []).map(normalizeSessionId));
  if (!newSession) return { ok: false, error: 'newSession 不能为空' };
  if (!known.has(newSession)) {
    return { ok: false, error: `新壳 ${newSession} 在会话底册里找不到（先用 taskline_list 确认；冷会话请传完整 sessionId）` };
  }
  return { ok: true };
}