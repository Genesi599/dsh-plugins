/**
 * 任务线 / 投递判定的纯逻辑。
 *
 * 2026-11-10 为拆分 `dsh-agent-tasks` / `dsh-queue-triage` 做准备，先从 hub-desktop-ui 搬出
 * **不依赖 hub / fs / ctx** 的那部分。搬这批的目的：把 12 个工具依赖闭包里的「无副作用」骨架
 * 先挪出来，缩小后续搬迁面。
 *
 * 搬入清单（原 hub-desktop-ui/index.js 行号）：
 *   INTERRUPT_IDLE_WAIT_MS       L553
 *   RESUME_MAX_PER_BOOT          L574
 *   ARCHIVE_MIN_AGE_MS           L711
 *   shouldSkipResumeByLedger     L1821
 *   looksTaskSpecificName        L1845
 *   deliveryConclusion           L1483
 *   goalDirective                L2047
 */

/** taskline_prompt 的 interrupt 模式默认等待上限（原 hub-desktop-ui:553）。 */
export const INTERRUPT_IDLE_WAIT_MS = 15000;

/** 单次启动最多续跑多少个被中断的会话（原 hub-desktop-ui:574）。 */
export const RESUME_MAX_PER_BOOT = 12;

/** 只清 72h 没动静的归档会话，刚归档的不动（原 hub-desktop-ui:711）。 */
export const ARCHIVE_MIN_AGE_MS = 72 * 60 * 60 * 1000;

/** 续跑账本已经记过（ledgerAt >= interruptedAt）→ 跳过，避免重复续跑。 */
export function shouldSkipResumeByLedger(ledgerAt, interruptedAt) {
  return typeof ledgerAt === 'number' && interruptedAt > 0 && ledgerAt >= interruptedAt;
}

/** 分身名看起来是不是「一个具体任务」（含「的/与/：」或超 12 字）而不是成员名。 */
export function looksTaskSpecificName(name) {
  const text = String(name || '').trim();
  if (!text) return false;
  if (/[的与：:]/.test(text)) return true;
  return [...text].length > 12;
}

/**
 * 把 taskline_prompt 的返回值归成一个结论词，供回报文案用：
 * failed / interrupted / triage / steer / queued / started。
 */
export function deliveryConclusion(value) {
  if (!value || value.ok !== true) return 'failed';
  if (value.interrupted) return 'interrupted';
  if (value.mode === 'triage' && value.triageSessionId) return 'triage';
  if (value.mode === 'steer' && value.targetRunning === true) return 'steer';
  if (value.targetRunning === true) return 'queued';
  return 'started';
}

/** 派活时附在任务书前的「本线目标」指令块。 */
export function goalDirective(goal) {
  return `【本线目标】${goal}。开工第一件事请调用 create_goal {objective: "${goal}", max_goal_rounds: 12}；`
    + `该目标达成后调用 update_goal complete 并在回报里写「目标已达成：<一句话证据>」。`
    + `若你发现目标状态是 inactive（DSH 重启/会话 resume 会自动解除武装），调用 update_goal {action:"resume"} 重新武装，不要重新 create_goal。`
    + `不要把目标拆散成顺手做完的其他事。\n\n`;
}

// ── 以下 4 个是 fs / 纯渲染辅助（2026-11-10 第 2 批从 hub-desktop-ui 搬入）──────────────
// 注意 readTaskFile 的路径推导改用本项目自己的 projectsDir 约定，
// 不再依赖 hub-desktop-ui 里那个签名不同的 boardPath(project, root)。

import { readFileSync as _readFileSync, writeFileSync as _writeFileSync, mkdirSync as _mkdirSync, renameSync as _renameSync } from 'node:fs';
import { dirname as _dirname, join as _join } from 'node:path';

/** 原子写 JSON：先写 .tmp 再 rename（原 hub-desktop-ui:1131）。 */
export function writeJsonAtomic(file, value) {
  const tmp = `${file}.tmp`;
  _mkdirSync(_dirname(file), { recursive: true });
  _writeFileSync(tmp, `${JSON.stringify(value, null, 2)}\n`, 'utf8');
  _renameSync(tmp, file);
}

/** 读 JSON 用于「读-改-写」：文件不存在视为空对象（原 :1146）。 */
export function readJsonForWrite(file) {
  let raw;
  try {
    raw = _readFileSync(file, 'utf8');
  } catch (error) {
    if (error && error.code === 'ENOENT') return { ok: true, value: {} };
    return { ok: false, error };
  }
  try {
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { ok: false, error: new Error('not a JSON object') };
    }
    return { ok: true, value: parsed };
  } catch (error) {
    return { ok: false, error };
  }
}

/** 项目名消毒（防目录穿越）：与 hub-desktop-ui 的 boardPath 同规则。 */
export function safeProjectName(project) {
  return String(project || '').replace(/[\\/:*?"<>|]/g, '_').replace(/\.\./g, '_').trim();
}

/** 读某项目的 tasks.json（原 :1056；路径改用 `.hub/projects/<p>/tasks.json`）。 */
export function readTaskFile(project, root = process.cwd()) {
  const name = safeProjectName(project);
  if (!name) return { ok: false, error: 'invalid project' };
  const tasksPath = projectTasksPathOf(name, root);
  try {
    const raw = _readFileSync(tasksPath, 'utf8');
    const parsed = JSON.parse(raw);
    const tasks = parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
    return { ok: true, project: name, path: tasksPath, tasks };
  } catch (error) {
    // 文件不存在是正常状态（还没派过任务）
    return { ok: false, project: name, path: tasksPath, tasks: {}, error: String(error && error.code) };
  }
}

/** 把 taskline_prompt 的返回体渲染成给人看的一句话（原 :1514）。 */
export function renderTasklinePrompt(value) {
  if (!value || !value.ok) return `派活失败：${(value && value.error) || 'unknown'}`;
  const conclusion = deliveryConclusion(value);
  const pending = value.pendingDispatches ?? '?';
  const status = value.targetRunning === undefined
    ? '未知'
    : (value.targetRunning ? '🔴 运行中' : '🟢 空闲');
  let outcome;
  if (conclusion === 'triage') {
    outcome = `已开**分诊分身**（mode=triage，triageSessionId=${value.triageSessionId}）「${value.triageTitle || ''}」`
      + '——它读完主线上下文后判定：纠偏/补充/紧急 → steer 进主线当前轮，独立任务 → 分身自己做；'
      + '给出【分诊结论】后**自动回收**';
  } else if (conclusion === 'steer') {
    outcome = `已按 steer 投递——会在它当前轮的下一个 step 边界插入，**不是排队**（本进程累计派发 ${pending} 条）`;
  } else if (conclusion === 'queued') {
    outcome = `已排队（本进程累计派发 ${pending} 条${value.queuedBefore ? `，派前已有 ${value.queuedBefore} 条` : ''}）`
      + '——它会先跑完当前轮';
  } else if (conclusion === 'interrupted') {
    outcome = `已中断其当前轮（保留已排队消息${value.textQueued ? '，本条已排入队列' : ''}${value.idle ? '，会话已空闲' : ''}）`;
  } else {
    outcome = '已直接开始处理';
  }
  return `目标状态：${status}；${outcome}`
    + `\n已派给「${value.title || value.sessionId}」（deliveredTo: ${value.sessionId}）`
    + (value.mode && value.mode !== 'queue' && value.mode !== 'triage' ? `；投递方式 mode=${value.mode}` : '')
    + (value.note ? `\n${value.note}` : '')
    + (value.goal
      ? (value.goalWritten
        ? `；目标已写入 tasks.json${value.goalTaskId ? `（task ${value.goalTaskId}${value.goalMatchedBy ? `，按 ${value.goalMatchedBy} 匹配` : ''}）` : ''}`
        : `；⚠️ tasks.json 未写入${value.goalError ? `：${value.goalError}` : ''}`
          + (value.candidates && value.candidates.length
            ? `\n候选任务线：${value.candidates.join(' / ')} —— 请带 task 参数重发` : ''))
        + (value.goalCreated
          ? '；已在会话内创建 goal ✓'
          : `；⚠️ 未能创建 goal：${value.goalFailed || 'unknown'}`)
      : '');
}

// ── 以下 4 个是带 hub/fs 依赖的中等块（2026-11-10 第 4 批从 hub-desktop-ui 搬入）─────────

import { readFileSync as _readF, readdirSync as _readdir } from 'node:fs';
import { join as _j } from 'node:path';

/** 某项目的 `.hub/projects/<name>` 目录（已做目录穿越消毒）；项目名非法返回 undefined。 */
export function projectDirOf(project, root = process.cwd()) {
  const name = safeProjectName(project);
  if (!name) return undefined;
  return _j(root, '.hub', 'projects', name);
}

/** 某项目的 tasks.json 路径（项目名非法返回 undefined）。 */
export function projectTasksPathOf(project, root = process.cwd()) {
  const dir = projectDirOf(project, root);
  return dir ? _j(dir, 'tasks.json') : undefined;
}

/**
 * 读所有项目 tasks.json 里登记过的 sessionId（白名单）。
 * 原 hub-desktop-ui:597。单个 tasks.json 坏了不挡整体；.hub/projects 不存在时返回空集。
 */
export function readRegisteredSessionIds(root) {
  const ids = new Set();
  try {
    const projectsRoot = _j(root, '.hub', 'projects');
    for (const dirName of _readdir(projectsRoot)) {
      try {
        const parsed = JSON.parse(_readF(_j(projectsRoot, dirName, 'tasks.json'), 'utf8'));
        for (const task of Array.isArray(parsed.tasks) ? parsed.tasks : []) {
          for (const sid of Array.isArray(task && task.sessionIds) ? task.sessionIds : []) {
            if (sid) ids.add(String(sid));
          }
        }
        const ms = parsed && typeof parsed.memberSessions === 'object' ? parsed.memberSessions : null;
        if (ms) for (const key of Object.keys(ms)) {
          if (ms[key]) ids.add(String(ms[key]));
        }
      } catch { /* 单个 tasks.json 坏了不挡整体 */ }
    }
  } catch { /* .hub/projects 不存在时白名单为空 */ }
  return ids;
}

/**
 * 投递模式决策（纯函数）：请求模式 + 目标是否在跑 + 分诊开关 + 目标是否分诊分身 → 实际模式。
 * 原 hub-desktop-ui:1382。只有 triage / steer / interrupt 是显式语义，其余一律 queue。
 */
export function planDelivery({ requestedMode, running, triageEnabled = true, targetIsTriage = false } = {}) {
  const requested = String(requestedMode || (triageEnabled ? 'triage' : 'queue')).toLowerCase();
  let mode = requested === 'steer' || requested === 'interrupt'
    ? requested
    : (requested === 'triage' && triageEnabled ? 'triage' : 'queue');
  let note = '';
  if (mode === 'steer' && !running) {
    mode = 'queue';
    note = '目标空闲，直接起一轮（steer 只对运行中的会话有意义，不是排队）';
  }
  if (mode === 'triage' && !running) {
    mode = 'queue';
    note = '目标空闲，直接起一轮（不需要分诊分身）';
  }
  if (mode === 'interrupt' && !running) {
    mode = 'queue';
    note = '目标空闲，无需中断，直接起一轮';
  }
  if (mode === 'triage' && targetIsTriage) {
    // 防套娃：对分诊分身再开分诊没有意义；改为 steer 插它的当前轮（它此刻必然在跑）
    mode = 'steer';
    note = '目标本身是分诊分身，不再开二级分诊；本条改为 steer 插进它的当前轮（不排队）';
  }
  return { mode, note };
}

/**
 * routing.json 守护：磁盘丢了影子里的非 _none 条目就补回并告警；同时把当前条目记进影子（只增不减）。
 * 原 hub-desktop-ui:1069。
 */
export function guardRoutingFile(project, root = process.cwd()) {
  try {
    const dir = projectDirOf(project, root);
    if (!dir) return;
    const file = _j(dir, 'routing.json');
    const shadowFile = _j(dir, '.routing-shadow.json');
    const current = readJsonForWrite(file);
    if (!current.ok) return; // 读不干净不动（同 writeJsonAtomic 纪律）
    const shadowRead = readJsonForWrite(shadowFile);
    const shadow = shadowRead.ok ? shadowRead.value : {};
    // ① 磁盘缺了影子里的非 _none 条目 → 补回 + 告警
    const missing = Object.entries(shadow)
      .filter(([key, value]) => value !== '_none' && !(key in current.value));
    for (const [key, value] of missing) current.value[key] = value;
    if (missing.length > 0) {
      writeJsonAtomic(file, current.value);
      console.warn(
        `[hub-core] routing guard: restored ${missing.length} lost entr${missing.length === 1 ? 'y' : 'ies'} (${project}) — some writer rewrote routing.json; first restored: ${missing[0][0]}=${missing[0][1]}`,
      );
    }
    // ② 把当前见到的非 _none 条目记进影子（只增不减）
    let shadowChanged = missing.length > 0 || !shadowRead.ok;
    for (const [key, value] of Object.entries(current.value)) {
      if (value !== '_none' && shadow[key] !== value) { shadow[key] = value; shadowChanged = true; }
    }
    if (shadowChanged) writeJsonAtomic(shadowFile, shadow);
  } catch (error) {
    console.warn(`[hub-core] routing guard failed: ${String(error && error.message)}`);
  }
}

/**
 * 分身归档后清账：从 tasks.json 的 avatars 与已归档任务的 members 里摘掉该分身名。
 * 原 hub-desktop-ui:1732。
 */
export function cleanCloneRegistry(project, fullName, root = process.cwd()) {
  const name = String(fullName || '').trim();
  if (!name || !name.includes('｜')) return { ok: true, removedAvatar: false, removedFromMembers: [], skipped: true };
  const file = projectTasksPathOf(project, root);
  if (!file) return { ok: false, error: 'invalid project', removedAvatar: false, removedFromMembers: [] };
  const read = readJsonForWrite(file);
  if (!read.ok) {
    return { ok: false, error: `tasks.json 读取失败：${String(read.error && read.error.message)}`, removedAvatar: false, removedFromMembers: [] };
  }
  const data = read.value;
  const tasks = Array.isArray(data.tasks) ? data.tasks : [];
  let removedAvatar = false;
  let changed = false;
  if (data.avatars && typeof data.avatars === 'object' && Object.prototype.hasOwnProperty.call(data.avatars, name)) {
    delete data.avatars[name];
    removedAvatar = true;
    changed = true;
  }
  const removedFromMembers = [];
  for (const task of tasks) {
    if (!task || typeof task !== 'object' || task.status !== 'archived') continue;
    if (!Array.isArray(task.members)) continue;
    const before = task.members.length;
    task.members = task.members.filter((m) => String(m).trim() !== name);
    if (task.members.length !== before) {
      removedFromMembers.push(String(task.id || task.title || ''));
      changed = true;
    }
  }
  if (!changed) return { ok: true, removedAvatar: false, removedFromMembers: [] };
  try {
    writeJsonAtomic(file, data);
  } catch (error) {
    return { ok: false, error: `写回失败：${String(error && error.message)}`, removedAvatar: false, removedFromMembers: [] };
  }
  return { ok: true, removedAvatar, removedFromMembers };
}

// ── 第 7 批（2026-11-10）：任务线 goal 写入 ───────────────────────────────────────────

/**
 * 把 goal 写进某会话所属任务线的 tasks.json。
 * 原 hub-desktop-ui:1443。
 *
 * 匹配优先级：① 显式 task 参数 ② sessionId 精确命中 ③ 成员名（分身取「｜」前基名）。
 * **命中多条时不盲取第一条**——同一成员常同时属于多条线，直接返回候选让人指定。
 *
 * P12-③（2026-11-02 用户令）：未显式传 task 时**拒绝覆盖已有 goal**
 * （之前按 sessionId/成员名命中后直接改写该线 goal，Tiddlywiki·Yat2 中过 2 次）。
 */
export function setTaskGoal(project, sessionId, agentName, goal, root = process.cwd(), taskId = '') {
  const file = projectTasksPathOf(project, root);
  if (!file) return { ok: false, error: 'invalid project' };
  const read = readJsonForWrite(file);
  if (!read.ok) return { ok: false, error: `tasks.json 读取失败：${String(read.error && read.error.message)}` };
  const data = read.value;
  const tasks = Array.isArray(data.tasks) ? data.tasks : null;
  if (!tasks) return { ok: false, error: 'tasks.json 没有 tasks 数组' };
  const id = String(sessionId || '');
  const name = String(agentName || '').trim();
  // 分身标题形如「成员｜任务」，匹配任务线时用基名
  const base = name.split('｜')[0].trim();
  const wantTask = String(taskId || '').trim();
  const idsOf = (task) => (Array.isArray(task.sessionIds) ? task.sessionIds.map(String)
    : (task.sessionIds && typeof task.sessionIds === 'object'
      ? Object.values(task.sessionIds).map(String) : []));
  const taskKey = (task) => String(task.id || task.title || '');

  let hit = null;
  let matchedBy = '';
  let ambiguous = null;

  // ① 显式指定任务线：直接用，不再猜
  if (wantTask) {
    hit = tasks.find((task) => task && typeof task === 'object'
      && (taskKey(task) === wantTask || String(task.title || '').trim() === wantTask)) || null;
    if (!hit) {
      return {
        ok: false,
        error: `指定的 task「${wantTask}」不存在`,
        candidates: tasks.filter((t) => t && typeof t === 'object').map(taskKey),
      };
    }
    matchedBy = 'explicit';
  }

  // ② sessionId 精确匹配（最强信号：注册表里的真实 session）
  if (!hit && id) {
    const bySession = tasks.filter((task) => task && typeof task === 'object' && idsOf(task).includes(id));
    if (bySession.length === 1) {
      hit = bySession[0];
      matchedBy = 'sessionId';
    } else if (bySession.length > 1) {
      ambiguous = bySession;
    }
  }

  // ③ 兜底按成员名匹配；命中多条时不盲取第一条
  if (!hit && !ambiguous && name) {
    const byMember = tasks.filter((task) => {
      if (!task || typeof task !== 'object') return false;
      const members = Array.isArray(task.members) ? task.members.map((m) => String(m).trim()) : [];
      if (!members.length) return false;
      return members.includes(name) || members.includes(base);
    });
    if (byMember.length === 1) {
      hit = byMember[0];
      matchedBy = 'member';
    } else if (byMember.length > 1) {
      ambiguous = byMember;
    }
  }

  if (ambiguous) {
    const candidates = ambiguous.map(taskKey);
    const labels = ambiguous.map((t) => `${taskKey(t)}(${String(t.title || '').trim().slice(0, 12)})`);
    return {
      ok: false,
      error: `多条任务线都含「${base || name || id}」，请用 task 参数指定：${labels.join(' / ')}`,
      ambiguous: true,
      candidates,
    };
  }
  if (!hit) return { ok: false, error: '找不到该会话所属的任务线（tasks.json 的 sessionIds/members 都没命中）' };

  // 未显式传 task 时，拒绝覆盖已有 goal
  const prevGoal = String(hit.goal || '').trim();
  if (!wantTask && prevGoal && prevGoal !== String(goal || '').trim()) {
    return {
      ok: false,
      error: `目标线「${taskKey(hit)}」已有 goal，且本条未带 task 参数 → 拒绝覆盖。`
        + `请带 task:"${taskKey(hit)}" 明确要改哪条线；原 goal：${prevGoal.slice(0, 60)}…`,
      candidates: tasks.filter((t) => t && typeof t === 'object').map(taskKey),
      needsTask: true,
    };
  }

  hit.goal = String(goal);
  hit.goalState = 'active';
  try {
    writeJsonAtomic(file, data);
  } catch (error) {
    return { ok: false, error: `写回失败：${String(error && error.message)}` };
  }
  return { ok: true, taskId: taskKey(hit), taskTitle: String(hit.title || ''), matchedBy };
}

/**
 * 清理全局头像账本里的**孤儿分身键**（2026-11-10 用户报「自测乙 / 权限自测 删不掉」）。
 *
 * 背景：分身归档时走 `cleanCloneRegistry`，但它清的是 **`<project>/tasks.json` 里的
 * `avatars`**，**不碰** `<root>/.hub/avatars.json` 这份全局表。`writeGlobalAvatar` 也只写不删。
 * 于是只要分身以别的方式消失（会话被强杀、磁盘目录没了、从未落盘），
 * 全局表里 `成员｜任务` 那个键就永久留着 —— project-room 照着它画图标，
 * 侧栏就永远挂着一条点不开、也归档不了的「幽灵分身」。
 *
 * 判据：键里含「｜」才算分身键；拿着当前**真实会话标题**列表比对，
 * 找不到任何标题以它为后缀的，就是孤儿。
 *
 * 安全护栏（重要）：
 *   · `titles` 为空数组时**直接返回不清理** —— 否则一次「会话列表读取失败」
 *     就会把整张表的分身键全删光。
 *   · 写回失败只记日志，不动原文件。
 *
 * @param {string} root   仓库根（`.hub/avatars.json` 所在）
 * @param {string[]} titles 当前真实会话标题（如 `应用开发 · DSH工程师｜自测乙`）
 * @returns {{ok:boolean, removed:string[], scanned:number}}
 */
export function purgeOrphanCloneAvatars(root = process.cwd(), titles = []) {
  const list = Array.isArray(titles) ? titles.map((t) => String(t || '')).filter(Boolean) : [];
  if (list.length === 0) return { ok: false, removed: [], scanned: 0, error: 'no-titles' };
  // 不用 runtime.js 的 globalAvatarsPath：runtime 已 import tasks，反向会循环依赖
  const file = _join(root, '.hub', 'avatars.json');
  const read = readJsonForWrite(file);
  if (!read.ok) return { ok: false, removed: [], scanned: 0, error: 'unreadable' };
  const data = read.value && typeof read.value === 'object' && !Array.isArray(read.value) ? read.value : {};
  const cloneKeys = Object.keys(data).filter((k) => k.includes('｜'));
  if (cloneKeys.length === 0) return { ok: true, removed: [], scanned: 0 };
  const removed = [];
  for (const key of cloneKeys) {
    // 分身键 `DSH工程师｜自测乙` 对应会话标题 `应用开发 · DSH工程师｜自测乙`
    const alive = list.some((title) => title === key || title.endsWith(`· ${key}`) || title.endsWith(key));
    if (!alive) {
      delete data[key];
      removed.push(key);
    }
  }
  if (removed.length === 0) return { ok: true, removed, scanned: cloneKeys.length };
  try {
    _mkdirSync(_dirname(file), { recursive: true });
    writeJsonAtomic(file, data);
  } catch (error) {
    return { ok: false, removed: [], scanned: cloneKeys.length, error: String((error && error.message) || error) };
  }
  return { ok: true, removed, scanned: cloneKeys.length };
}

/**
 * 闲置任务线默认阈值（单位：轮）。轮 = 任务线被编辑的次数，不是墙钟时间。
 */
export const AUTO_ARCHIVE_DEFAULT_ROUNDS = 30;

const TASK_GOAL_STATES = new Set(['active', 'done', 'blocked', 'pending']);

/**
 * 任务线状态变更 + **事件驱动的闲置自动归档**（2026-11-11 用户令）。
 *
 * 为什么按「轮」不按时间：用户要求「超过多少轮（编辑任务线的次数）没有涉及的任务线就自动归档，
 * 不要用轮询，用事件驱动」。所以这里不引入任何定时器 —— 每次有 agent 改任务线（本函数被调用）
 * 就是一轮，顺手把「超阈值没被触及」的 active 线归档掉。
 *
 * 数据落点（tasks.json）：
 *   - `round`                 全局轮次计数
 *   - `autoArchiveRounds`     阈值（缺省 AUTO_ARCHIVE_DEFAULT_ROUNDS）
 *   - `task.lastTouchRound`   该线最后一次被触及的轮次
 *   - `task.autoArchivedAtRound` 自动归档发生的轮次（人工归档不写）
 *
 * 旧数据没有 round / lastTouchRound 时：本次写盘补成当前轮，不会一次性误归档。
 *
 * @param {object} data tasks.json 的内容（就地修改）
 * @param {{taskId?: string, status?: string, goalState?: string, autoArchiveRounds?: number}} patch
 * @returns {{changed: boolean, round: number, autoArchived: string[], error?: string}}
 */
export function applyTaskStatusMutation(data, patch = {}) {
  const wrote = data && typeof data === 'object' ? data : {};
  const roundBefore = Number(wrote.round) || 0;
  const status = patch.status === 'archived' ? 'archived'
    : (patch.status === 'active' ? 'active' : '');
  const goalState = typeof patch.goalState === 'string' && TASK_GOAL_STATES.has(patch.goalState)
    ? patch.goalState : '';
  const taskId = String(patch.taskId || '');
  if (!status && !goalState) {
    return {
      changed: false,
      round: roundBefore,
      autoArchived: [],
      error: 'status/goalState 至少给一个（status: active|archived；goalState: active|done|blocked|pending）',
    };
  }

  const round = roundBefore + 1;
  let changed = false;
  const applyPatch = (task) => {
    if (!task || typeof task !== 'object' || Array.isArray(task)) return;
    if (status) task.status = status;
    if (goalState) task.goalState = goalState;
    task.lastTouchRound = round;
    changed = true;
  };
  if (Array.isArray(wrote.tasks)) {
    for (const task of wrote.tasks) {
      if (task && (String(task.id) === taskId || String(task.title) === taskId)) applyPatch(task);
    }
  } else if (wrote[taskId] && typeof wrote[taskId] === 'object') {
    applyPatch(wrote[taskId]);
  }
  if (Number(patch.autoArchiveRounds) > 0) {
    wrote.autoArchiveRounds = Math.floor(Number(patch.autoArchiveRounds));
  }
  if (!changed) {
    return { changed: false, round: roundBefore, autoArchived: [] };
  }

  wrote.round = round;
  const threshold = Number(wrote.autoArchiveRounds) > 0
    ? Math.floor(Number(wrote.autoArchiveRounds)) : AUTO_ARCHIVE_DEFAULT_ROUNDS;
  const autoArchived = [];
  const lanes = Array.isArray(wrote.tasks)
    ? wrote.tasks
    : Object.values(wrote).filter((value) => value && typeof value === 'object'
      && !Array.isArray(value) && typeof value.title === 'string');
  for (const lane of lanes) {
    if (!lane || typeof lane !== 'object' || Array.isArray(lane)) continue;
    if (lane.status === 'archived') continue;
    const last = Number(lane.lastTouchRound);
    if (!Number.isFinite(last)) { lane.lastTouchRound = round; continue; }
    if (round - last > threshold) {
      lane.status = 'archived';
      lane.autoArchivedAtRound = round;
      autoArchived.push(String(lane.id || lane.title || ''));
    }
  }
  return { changed: true, round, autoArchived };
}
