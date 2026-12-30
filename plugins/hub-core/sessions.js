/**
 * 会话治理：标题判重（旧壳改名）+ 归档会话磁盘清理。
 *
 * 2026-11-10 第 6 批从 hub-desktop-ui 搬出。两个函数只依赖 `ctx` 的 service
 * （sessionController / workspaceRegistry）与 node 内置，不碰插件自身状态。
 *
 * 搬入清单（原 hub-desktop-ui/index.js 行号）：
 *   dedupeActiveTitles     L618 (77 行)
 *   pruneArchivedSessions  L709 (86 行)
 *   ARCHIVE_KEEP_MAX       L696
 */
import { appendFileSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

import { hostRoot } from './host-root.js';
import { readRegisteredSessionIds } from './tasks.js';
import { ARCHIVE_MIN_AGE_MS } from './tasks.js';

/** 归档保留上限（2026-10-24 用户令「归档自动清理，最多保留 N 个」）。 */
export const ARCHIVE_KEEP_MAX = 100;
const normSessionId = (id) => String(id).replace(/^session-/, '').toLowerCase();

/**
 * 磁盘上仍存在的会话目录 → 最后活动时间（目录内最新文件 mtime）。
 *
 * 2026-12-30 事故：标题判重原先只读 projcache，把一条**没有磁盘目录的缓存残影**
 * 当成更新的同名胜者，把真正在用的本体 `session-6232f941…` 改名为「（旧壳 10-28）」，
 * 侧栏立刻没有了「视网膜课题 · 生信分析师」。缓存不是存在证明；判重只能裁判真实
 * 落盘的会话。同时用最后活动时间而不是 createdAt 决定未登记成员的胜负：本体可以
 * 是几个月前创建的旧会话，createdAt 老不等于它是旧壳。
 */
function scanOnDiskSessions(sessionsRoot) {
    const live = new Map();
    let workspaces = [];
    try { workspaces = readdirSync(sessionsRoot, { withFileTypes: true }); } catch { return live; }
    for (const workspaceDir of workspaces) {
      if (!workspaceDir.isDirectory()) continue;
      const rootPath = join(sessionsRoot, workspaceDir.name);
      let entries = [];
      try { entries = readdirSync(rootPath, { withFileTypes: true }); } catch { continue; }
      for (const entry of entries) {
        if (!entry.isDirectory()) continue;
        const dir = join(rootPath, entry.name);
        let newest = 0;
        try {
          for (const file of readdirSync(dir, { withFileTypes: true })) {
            if (!file.isFile()) continue;
            const st = statSync(join(dir, file.name));
            if (st.mtimeMs > newest) newest = st.mtimeMs;
          }
        } catch { continue; }
        if (newest <= 0) continue;
        const prev = live.get(entry.name);
        if (!prev || newest > prev.lastActive) live.set(entry.name, { lastActive: newest });
      }
    }
    return live;
}

/**
 * 把同名（非归档）会话的「旧壳」改名加时间戳，避免侧栏出现多条一模一样标题。
 * 保留规则：**在 tasks.json 里登记过的优先**，其次最近活动者优先（见 scanOnDiskSessions）。
 * 原 hub-desktop-ui:618。
 */
export async function dedupeActiveTitles(ctx, options = {}) {
  const result = { renamed: [], skipped: 0 };
  try {
    const controller = ctx.get('sessionController');
    const registry = ctx.get('workspaceRegistry');
    if (!controller || typeof controller.rename !== 'function') return { ...result, error: 'rename 不可用' };
    const archived = new Set(
      registry && Array.isArray(registry.archivedSessionIds)
        ? registry.archivedSessionIds.map(String) : [],
    );
    const isArchived = (sid) => archived.has(sid) || archived.has(normSessionId(sid));

    // options 仅供隔离回归测试注入临时目录；生产一律用真实 ~/.dsh 与仓库根。
    const home = options.home || homedir();
    const hubRoot = options.hubRoot || hostRoot(ctx);
    const cacheDir = join(home, '.dsh', 'storages', 'session_projcache', 'sessions');
    const onDisk = scanOnDiskSessions(join(home, '.dsh', 'sessions'));
    let files = [];
    try { files = readdirSync(cacheDir); } catch { return result; }

    const rows = [];
    for (const file of files) {
      if (!file.endsWith('.json')) continue;
      const sid = file.slice(0, -5);
      if (isArchived(sid)) continue; // 归档的不参与判重
      const disk = onDisk.get(sid);
      if (!disk) { result.skipped += 1; continue; } // 缓存残影 / 从未落盘，不能当胜者
      try {
        const parsed = JSON.parse(readFileSync(join(cacheDir, file), 'utf8'));
        const rec = (parsed && parsed.record) || parsed || {};
        const r = rec.rows || {};
        const pick = (key) => {
          const cell = r[key];
          return cell && typeof cell === 'object' && 'val' in cell ? cell.val : cell;
        };
        const title = String(pick('title') || '');
        if (!title.trim()) continue;
        const createdAt = (rec.identity && rec.identity.createdAt) || 0;
        rows.push({ sid, title, createdAt, lastActive: disk.lastActive });
      } catch { /* 单条坏文件跳过 */ }
    }

    const byTitle = new Map();
    for (const row of rows) {
      if (!byTitle.has(row.title)) byTitle.set(row.title, []);
      byTitle.get(row.title).push(row);
    }

    const registered = readRegisteredSessionIds(hubRoot);
    const taken = new Set(rows.map((row) => row.title));
    for (const [title, group] of byTitle) {
      if (group.length < 2) continue;
      group.sort((a, b) => (Number(registered.has(b.sid)) - Number(registered.has(a.sid)))
        || (b.lastActive - a.lastActive)
        || (b.createdAt - a.createdAt));
      for (const loser of group.slice(1)) {
        if (title.includes('（旧壳 ')) continue; // 已是旧壳命名，不再叠
        const winner = group[0];
        const when = new Date(loser.createdAt || Date.now());
        const stamp = `${String(when.getMonth() + 1).padStart(2, '0')}-${String(when.getDate()).padStart(2, '0')}`;
        let next = `${title}（旧壳 ${stamp}）`;
        let n = 2;
        while (taken.has(next)) { next = `${title}（旧壳 ${stamp}-${n}）`; n += 1; }
        try {
          await controller.rename({ sessionId: loser.sid, title: next });
          taken.add(next);
          const kept = winner.sid.slice(-8);
          result.renamed.push(`${loser.sid.slice(-8)}→${next}`);
          if (!result.decisions) result.decisions = [];
          result.decisions.push({
            loser: loser.sid,
            kept: winner.sid,
            title,
            reason: registered.has(winner.sid) ? 'registered' : 'latest-activity',
          });
          rows.push({ ...loser, title: next });
        } catch (error) {
          result.error = String((error && error.message) || error);
        }
      }
    }

    if (result.renamed.length > 0) {
      try {
        const detail = (result.decisions || []).map((d) => `${d.loser.slice(-8)}→${d.kept.slice(-8)}(${d.reason})`).join(' | ');
        appendFileSync(join(hubRoot, '.hub', 'dedupe-titles.log'),
          `${new Date().toISOString()} renamed ${result.renamed.join(' | ')}${detail ? `  [kept ${detail}]` : ''}\n`, 'utf8');
      } catch { /* 日志失败不影响 */ }
      console.log(`[hub-core] dedupe active titles: ${result.renamed.join(' | ')}`);
    }
    return result;
  } catch (error) {
    return { ...result, error: String((error && error.message) || error) };
  }
}

/**
 * 归档会话的磁盘级清理：
 *   ① 悬挂条目统计（归档集合里有、磁盘目录已不存在的 id）—— **只统计不 unarchive**，
 *      见下面 2026-11-11 的说明（unarchive 会造幽灵会话）
 *   ② 超过 ARCHIVE_KEEP_MAX 时，最久没动静的优先删（72h 观察期内不动）；
 *      删目录前也**不再 unarchive**，让它留在归档集合里保持隐藏
 * ⚠️ 两处都不 unarchive 之后，也不再需要「先 unarchive 再删」那个顺序约束
 *    （registry 写盘把条目倒回来的乒乓只在「移除了条目」时才会发生）。
 * 顺序不能反：**先 unarchive 再删目录**，否则 registry 下次写盘又把条目倒回来（2026-10-24 乒乓实测）。
 * 原 hub-desktop-ui:709。
 */
export async function pruneArchivedSessions(ctx) {
  const result = { deleted: [], purgedDangling: 0, skippedWhitelist: 0, kept: 0 };
  try {
    const registry = ctx.get('workspaceRegistry');
    if (!registry || !Array.isArray(registry.archivedSessionIds)
      || typeof registry.unarchiveSession !== 'function') return result;
    // 真源 = registry 内存集合；**磁盘目录存在**才算实际占用的归档（内存里可能残留
    // 已删条目——registry 每次写盘都会倒回来，不能手改 workspace.json 跟它打架）
    const registered = readRegisteredSessionIds(hostRoot(ctx));

    // 收集磁盘上的会话目录（id → {dir, mtime}）
    const root = join(homedir(), '.dsh', 'sessions');
    const byId = new Map();
    const walk = (dir, depth) => {
      let ents = [];
      try { ents = readdirSync(dir, { withFileTypes: true }); } catch { return; }
      for (const ent of ents) {
        if (!ent.isDirectory()) continue;
        const full = join(dir, ent.name);
        if (/^session-[0-9a-f-]{20,}$/i.test(ent.name)
          || /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(ent.name)) {
          let mtime = 0;
          try { mtime = statSync(join(full, 'session.v4.jsonl.zstd')).mtimeMs; } catch {
            try { mtime = statSync(full).mtimeMs; } catch { continue; }
          }
          byId.set(ent.name, { dir: full, mtime });
          continue;
        }
        if (depth < 2) walk(full, depth + 1);
      }
    };
    walk(root, 0);

    const logLine = (text) => {
      try { appendFileSync(join(hostRoot(ctx), '.hub', 'deleted-sessions.log'), `${text}\n`, 'utf8'); } catch { /* 日志失败不挡清理 */ }
    };

    // ① 悬挂条目：归档集合里有、磁盘目录已不存在的 id。
    // ⚠️ 2026-11-11 ⭐ 修幽灵会话（用户报「哪儿来的随机信使」）：这里**绝不能 unarchive**。
    // 旧实现是 `unarchiveSession(id)`，理由是「内存+文件同源清除，目录都没了 unarchive 也不会
    // 让它出现在侧栏」——**这个前提是错的**：侧栏 project-room 的过滤是
    // `if (archived.has(id)) continue;`，unarchive 之后它就从「隐藏」变成「活跃」，
    // 而磁盘目录已经没了 → 侧栏出现一条点开就报 `session/not-found` 的幽灵行，
    // 只有刷新/重启才会消失；而 prune 在每次归档/分诊时都会跑，cap 又是 100，
    // 于是**每超一次上限就新长一条幽灵**。
    // 正确做法：**让它留在归档集合里**（归档+无目录 = 一直隐藏，正是我们要的）。
    // 不再 unarchive 也就没有「registry 写盘把条目倒回来」的乒乓问题——我们压根没删它。
    const archived = registry.archivedSessionIds.map(String);
    const effective = [];
    for (const id of archived) {
      if (byId.has(id)) { effective.push(id); continue; }
      result.purgedDangling += 1;   // 只统计，不 unarchive（见上面的 2026-11-11 说明）
    }

    // ② 上限裁剪：effective（真实占磁盘的归档）超 ARCHIVE_KEEP_MAX → 最旧优先删
    const candidates = [];
    for (const id of effective) {
      if (registered.has(id)) { result.skippedWhitelist += 1; continue; }
      const info = byId.get(id);
      if (info) candidates.push({ id, ...info });
    }
    candidates.sort((a, b) => a.mtime - b.mtime);
    const now = Date.now();
    const toDelete = Math.max(0, effective.length - ARCHIVE_KEEP_MAX);
    const deletable = [];
    for (const c of candidates) {
      if (deletable.length >= toDelete) break;
      if (now - c.mtime < ARCHIVE_MIN_AGE_MS) continue; // 72h 观察期内
      deletable.push(c);
    }

    for (const c of deletable) {
      try {
        // ⚠️ 2026-11-11 ⭐ **不要 unarchive**（旧实现有这个调用，是幽灵会话的第二个来源）：
        // 被删的目录只属于「已归档」会话；只要它继续留在 archivedSessionIds 里，
        // 侧栏就永远隐藏它。反过来 unarchive 再删目录 = 造出一条点开就 not-found 的活跃幽灵。
        // 也不再有「registry 下次写盘又把条目倒回来」的乒乓——条目本来就没被移除。
        rmSync(c.dir, { recursive: true, force: true });
        try { rmSync(join(homedir(), '.dsh', 'storages', 'session_projcache', 'sessions', `${c.id}.json`), { force: true }); } catch { /* 缓存没了无所谓 */ }
        result.deleted.push(c.id.slice(-8));
        logLine(`${new Date().toISOString()} deleted archived session ${c.id} (mtime=${new Date(c.mtime).toISOString()}, cap=${ARCHIVE_KEEP_MAX})`);
      } catch (error) {
        console.warn(`[hub-core] prune delete failed for ${c.id}: ${String((error && error.message) || error)}`);
      }
    }
    result.kept = effective.length - result.deleted.length;
    if (result.deleted.length || result.purgedDangling) {
      console.log(`[hub-core] pruned ${result.deleted.length} archived (kept=${result.kept}, whitelist=${result.skippedWhitelist}, dangling=${result.purgedDangling})`);
    }
    return result;
  } catch (error) {
    console.warn('[hub-core] prune crashed:', String((error && error.message) || error));
    return { ...result, error: String((error && error.message) || error) };
  }
}
