/**
 * 公共看板 ⇄ 任务线 的解析与回写（2026-11-11 用户令）。
 *
 * 定下的模型：**`board.md` 是唯一可编辑真源**，任务线（群聊卡片 / 侧栏 / 归档区）
 * 是它 `## 任务线` 段的投影。所以：
 *   - 解析：`parseBoardLanes(boardText)` → 线数组（含 id / 标题 / 目标 / 状态 / 结论）
 *   - 回写：`patchBoardLane(boardText, { id|title, status, goalState, conclusion })`
 *           → 只改那一行的字段，其余原文逐字节保留
 *
 * 格式（人读机读同一份）：
 *
 *   ## 任务线
 *
 *   ### 任务线维护
 *   - 目标: 每轮开头对齐看板，不出现归档空壳与在办漏
 *   - 状态: active
 *    *   - 结论: （完成后填一句）
 *   - id: t7                 ← 可选；缺省用标题 slug（保历史 routing 时才需要）
 *
 * 容错：全角冒号 / 前后空格 / 字段名大小写都不计较；某条线解析失败只跳过它并记 warning。
 */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

import { AUTO_ARCHIVE_DEFAULT_ROUNDS, writeJsonAtomic } from './tasks.js';

/** 允许的线状态。archived 表示归档（对应 tasks.json 的 status=archived）。 */
export const LANE_STATES = ['active', 'done', 'blocked', 'archived'];

/** 任务线段的标题（允许前后空格）。 */
const SECTION_RE = /^##\s*任务线\s*$/m;

/** 「- 目标: xxx」「- 状态：xxx」都认。 */
const FIELD_RE = /^\s*[-*]\s*([^\s:：]+)\s*[:：]\s*(.*)$/;

/** 标题 → slug（同时用作缺省 id）。中文保留，只把空白与标点压成连字符。 */
export function slugOf(title) {
  return String(title || '')
    .trim()
    .toLowerCase()
    .replace(/[`"'’“”]/g, '')
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60) || 'lane';
}

/** board 的单一「状态」字段 → tasks.json 的 { status, goalState }。 */
export function stateToTaskFields(state) {
  const value = String(state || '').trim().toLowerCase();
  if (value === 'archived') return { status: 'archived', goalState: 'done' };
  if (value === 'done') return { status: 'active', goalState: 'done' };
  if (value === 'blocked') return { status: 'active', goalState: 'blocked' };
  return { status: 'active', goalState: 'active' };
}

/** tasks.json 的 { status, goalState } → board 的单一状态（回写用）。 */
export function taskFieldsToState(task) {
  if (!task) return 'active';
  if (task.status === 'archived') return 'archived';
  if (task.goalState === 'done') return 'done';
  if (task.goalState === 'blocked') return 'blocked';
  return 'active';
}

/**
 * 解析看板的 `## 任务线` 段。
 *
 * @param {string} boardText board.md 全文
 * @returns {{lanes: Array<object>, warnings: string[], found: boolean}}
 *   lane = { id, title, goal, state, conclusion, line: number }
 *   found=false 表示整段缺失（调用方应保留既有投影，不要清空）
 */
export function parseBoardLanes(boardText) {
  const text = String(boardText || '');
  const lines = text.split(/\r?\n/);
  const warnings = [];
  const lanes = [];

  const start = lines.findIndex((line) => SECTION_RE.test(line.trim()) || /^##\s*任务线\s*$/.test(line));
  if (start < 0) return { lanes, warnings, found: false };

  // 段尾 = 下一个二级标题（或文件结束）
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^##\s+\S/.test(lines[i]) && !/^###/.test(lines[i])) { end = i; break; }
  }

  let current = null;
  const flush = () => {
    if (!current) return;
    const missing = ['目标', '状态'].filter((key) => !current.raw[key]);
    if (missing.length > 0) {
      warnings.push(`任务线「${current.title}」缺字段：${missing.join('、')}（已跳过）`);
    } else if (!LANE_STATES.includes(String(current.raw['状态']).trim().toLowerCase())) {
      warnings.push(`任务线「${current.title}」状态「${current.raw['状态']}」不是 ${LANE_STATES.join('/')}（已跳过）`);
    } else {
      lanes.push({
        id: String(current.raw.id || current.raw['id'] || slugOf(current.title)).trim(),
        title: current.title,
        goal: String(current.raw['目标'] || '').trim(),
        state: String(current.raw['状态'] || '').trim().toLowerCase(),
        // 2026-11-12 用户令「任务线不用绑定成员」：不再解析/输出成员，线按 routing 归消息。
        conclusion: String(current.raw['结论'] || '').trim(),
        line: current.line,
      });
    }
    current = null;
  };

  for (let i = start + 1; i < end; i += 1) {
    const line = lines[i];
    const heading = /^###\s+(.*)$/.exec(line);
    if (heading) {
      flush();
      current = { title: heading[1].trim(), raw: {}, line: i + 1 };
      continue;
    }
    if (!current) continue;
    const field = FIELD_RE.exec(line);
    if (!field) continue;
    const key = field[1].trim();
    const value = field[2].trim();
    // 字段名统一成小写英文 id / 中文原名，两种都存，方便后面取
    if (key.toLowerCase() === 'id') current.raw.id = value;
    else current.raw[key] = value;
  }
  flush();

  return { lanes, warnings, found: true };
}

/**
 * 回写：把某条线的字段改掉，**只动那几行**，其余原文逐字节保留。
 *
 * @param {string} boardText
 * @param {{id?: string, title?: string, state?: string, goal?: string, conclusion?: string}} patch
 * @returns {{text: string, changed: boolean, error?: string}}
 */
export function patchBoardLane(boardText, patch = {}) {
  const text = String(boardText || '');
  const lines = text.split(/\r?\n/);
  const start = lines.findIndex((line) => /^##\s*任务线\s*$/.test(line));
  if (start < 0) return { text, changed: false, error: 'board.md 里没有「## 任务线」段' };

  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^##\s+\S/.test(lines[i]) && !/^###/.test(lines[i])) { end = i; break; }
  }

  const wantId = String(patch.id || '').trim();
  const wantTitle = String(patch.title || '').trim();
  let laneStart = -1;
  let laneEnd = end;
  for (let i = start + 1; i < end; i += 1) {
    const heading = /^###\s+(.*)$/.exec(lines[i]);
    if (!heading) continue;
    if (laneStart >= 0) { laneEnd = i; break; }
    const title = heading[1].trim();
    if ((wantTitle && title === wantTitle) || (wantId && slugOf(title) === wantId)) laneStart = i;
  }
  if (laneStart < 0) {
    // 也允许通过显式 `- id:` 命中
    if (wantId) {
      for (let i = start + 1; i < end; i += 1) {
        const field = FIELD_RE.exec(lines[i]);
        if (field && field[1].trim().toLowerCase() === 'id' && field[2].trim() === wantId) {
          for (let j = i; j >= start + 1; j -= 1) {
            if (/^###\s+/.test(lines[j])) { laneStart = j; break; }
          }
          for (let j = i + 1; j < end; j += 1) {
            if (/^###\s+/.test(lines[j])) { laneEnd = j; break; }
          }
          break;
        }
      }
    }
  }
  if (laneStart < 0) return { text, changed: false, error: `找不到任务线「${wantTitle || wantId}」` };

  const setField = (label, value) => {
    if (value === undefined || value === null) return false;
    for (let i = laneStart + 1; i < laneEnd; i += 1) {
      const field = FIELD_RE.exec(lines[i]);
      if (!field) continue;
      if (field[1].trim() !== label) continue;
      const next = `- ${label}: ${value}`;
      if (lines[i] === next) return false;
      lines[i] = next;
      return true;
    }
    // 字段不存在 → 追加在条目末尾（跳过尾部空行）
    let insertAt = laneEnd;
    while (insertAt - 1 > laneStart && lines[insertAt - 1].trim() === '') insertAt -= 1;
    lines.splice(insertAt, 0, `- ${label}: ${value}`);
    laneEnd += 1;
    return true;
  };

  let changed = false;
  if (patch.goal !== undefined) changed = setField('目标', String(patch.goal).trim()) || changed;
  if (patch.state !== undefined) changed = setField('状态', String(patch.state).trim()) || changed;
  if (patch.conclusion !== undefined) changed = setField('结论', String(patch.conclusion).trim()) || changed;

  return { text: lines.join('\n'), changed };
}

/**
 * 把解析出来的线映射成 tasks.json 结构（供现有群聊/侧栏直接消费）。
 * 保留既有 tasks.json 里的 `round` / `autoArchiveRounds` / `lastTouchRound` 等运行态字段。
 *
 * @param {Array<object>} lanes parseBoardLanes().lanes
 * @param {object} existing 现有 tasks.json 内容（可为空）
 * @returns {object} 新的 tasks.json 内容
 */
export function lanesToTaskFile(lanes, existing = {}) {
  const prev = existing && typeof existing === 'object' ? existing : {};
  const prevById = new Map();
  const prevByTitle = new Map();
  for (const task of Array.isArray(prev.tasks) ? prev.tasks : []) {
    if (!task) continue;
    if (task.id) prevById.set(String(task.id), task);
    if (task.title) prevByTitle.set(String(task.title), task);
  }
  const tasks = lanes.map((lane) => {
    const old = prevById.get(lane.id) || prevByTitle.get(lane.title) || {};
    const { status, goalState } = stateToTaskFields(lane.state);
    // 不写 members / sessionIds：任务线与成员解绑（2026-11-12 用户令），
    // 消息归属只由 routing.json 决定；卡片成员区留空，输入投递落 lead。
    const { members: _ignoredMembers, sessionIds: _ignoredSessions, ...rest } = old || {};
    return {
      ...rest,
      id: lane.id,
      title: lane.title,
      goal: lane.goal,
      goalState,
      status,
      ...(lane.conclusion ? { conclusion: lane.conclusion } : {}),
    };
  });
  // 看板只放在办线；已归档线留在 tasks.json 里，群聊「已归档」区照旧能列出
  //（看板 archive 段是文字留档，不是 UI 数据源）。
  const boardIds = new Set(tasks.map((task) => String(task.id)));
  const archivedKept = (Array.isArray(prev.tasks) ? prev.tasks : [])
    .filter((task) => task && task.status === 'archived' && !boardIds.has(String(task.id)));
  const out = { ...prev, tasks: [...tasks, ...archivedKept] };
  out.round = Number(prev.round) || 1;
  // 新出现的线（看板新加、tasks.json 里没有）给当前轮的 lastTouchRound，
  // 这样自动归档不会把它当「闲置很久」立刻收掉。
  for (const task of tasks) {
    if (!Number.isFinite(Number(task.lastTouchRound))) task.lastTouchRound = out.round;
  }
  return out;
}

/**
 * 把看板投影成 tasks.json，并在同一次调用里做「编辑即轮次」的自动归档。
 *
 * 事件驱动（无定时器）：只有看板内容真的变了（sha1 不同）才 round += 1；
 * 变了的线（目标/状态/结论与上次投影不同）打 lastTouchRound = 本轮；
 * 超过 autoArchiveRounds 轮没被触及的 active 线 → 自动归档，并**回写看板**的 `- 状态:`。
 *
 * @param {string} project 项目名
 * @param {string} root 仓库根（hostRoot）
 * @returns {{applied: boolean, reason?: string, warnings?: string[], lanes?: number, autoArchived?: string[]}}
 */
export function syncBoardLanes(project, root) {
  const boardFile = join(root, '.hub', 'projects', project, 'board.md');
  if (!existsSync(boardFile)) return { applied: false, reason: 'no-board' };
  let board = '';
  try { board = readFileSync(boardFile, 'utf8'); } catch (error) {
    return { applied: false, reason: `board unreadable: ${String(error && error.message)}` };
  }
  const parsed = parseBoardLanes(board);
  if (!parsed.found) return { applied: false, reason: 'no-lane-section', warnings: parsed.warnings };

  const tasksFile = join(dirname(boardFile), 'tasks.json');
  let existing = {};
  try { existing = existsSync(tasksFile) ? JSON.parse(readFileSync(tasksFile, 'utf8') || '{}') : {}; }
  catch (error) { existing = {}; }

  const projected = lanesToTaskFile(parsed.lanes, existing);
  const hash = createHash('sha1').update(board).digest('hex');
  const changedBoard = hash !== String(existing.boardHash || '');
  const autoArchived = [];
  projected.boardHash = hash;

  if (changedBoard) {
    const round = (Number(existing.round) || 0) + 1;
    projected.round = round;
    const prevById = new Map();
    const prevByTitle = new Map();
    for (const task of Array.isArray(existing.tasks) ? existing.tasks : []) {
      if (task && task.id) prevById.set(String(task.id), task);
      if (task && task.title) prevByTitle.set(String(task.title), task);
    }
    for (const task of projected.tasks) {
      const old = prevById.get(task.id) || prevByTitle.get(task.title);
      const touched = !old
        || String(old.goal || '') !== String(task.goal || '')
        || String(old.status || '') !== String(task.status || '')
        || String(old.goalState || '') !== String(task.goalState || '')
        || String(old.conclusion || '') !== String(task.conclusion || '');
      if (touched) task.lastTouchRound = round;
    }
    const threshold = Number(existing.autoArchiveRounds) > 0
      ? Math.floor(Number(existing.autoArchiveRounds)) : AUTO_ARCHIVE_DEFAULT_ROUNDS;
    for (const task of projected.tasks) {
      if (task.status === 'archived') continue;
      const last = Number(task.lastTouchRound);
      if (!Number.isFinite(last)) { task.lastTouchRound = round; continue; }
      if (round - last > threshold) {
        task.status = 'archived';
        task.goalState = 'done';
        task.autoArchivedAtRound = round;
        autoArchived.push(task.id);
      }
    }
  }

  try { writeJsonAtomic(tasksFile, projected); } catch (error) {
    return { applied: false, reason: `tasks write failed: ${String(error && error.message)}` };
  }

  // 自动归档结果回写看板（保持「看板是真源」）
  if (autoArchived.length > 0) {
    let next = board;
    for (const id of autoArchived) {
      const patched = patchBoardLane(next, { id, state: 'archived' });
      if (patched.changed) next = patched.text;
    }
    if (next !== board) {
      try {
        writeFileSync(boardFile, next, 'utf8');
        board = next;
        projected.boardHash = createHash('sha1').update(board).digest('hex');
        try { writeJsonAtomic(tasksFile, projected); } catch (error) { /* 二次写盘失败不挡读 */ }
      } catch (error) { /* 回写失败不挡读 */ }
    }
  }

  return {
    applied: true,
    warnings: parsed.warnings,
    lanes: projected.tasks.length,
    ...(autoArchived.length ? { autoArchived } : {}),
  };
}

/**
 * 群聊/侧栏的写操作 → **回写看板**（用户令 A：直接回写），再投影回 tasks.json。
 *
 * @returns {{handled: boolean, changed?: boolean, error?: string}}
 *   handled=false 表示看板里没有这条线（或没有任务线段），调用方应回退到直接改 tasks.json
 */
export function patchLaneInBoard(project, root, patch = {}) {
  // 调用方可能传 tasks.json 那套字段（taskId + status + goalState），
  // 这里统一翻译成看板的单一「状态」字段。
  const state = patch.state !== undefined ? String(patch.state)
    : (patch.status === 'archived' ? 'archived'
      : patch.goalState === 'done' ? 'done'
        : patch.goalState === 'blocked' ? 'blocked'
          : (patch.status === 'active' || patch.goalState === 'active') ? 'active' : undefined);
  const target = {
    id: patch.id || patch.taskId,
    title: patch.title,
    ...(state === undefined ? {} : { state }),
    ...(patch.goal === undefined ? {} : { goal: patch.goal }),
    ...(patch.conclusion === undefined ? {} : { conclusion: patch.conclusion }),
  };
  const boardFile = join(root, '.hub', 'projects', project, 'board.md');
  if (!existsSync(boardFile)) return { handled: false };
  let board = '';
  try { board = readFileSync(boardFile, 'utf8'); } catch (error) { return { handled: false }; }
  const parsed = parseBoardLanes(board);
  if (!parsed.found) return { handled: false };
  const patched = patchBoardLane(board, target);
  if (!patched.changed) return { handled: true, changed: false, error: patched.error };
  try {
    writeFileSync(boardFile, patched.text, 'utf8');
  } catch (error) {
    return { handled: true, changed: false, error: String(error && error.message) };
  }
  const synced = syncBoardLanes(project, root);
  return { handled: true, changed: true, synced };
}
