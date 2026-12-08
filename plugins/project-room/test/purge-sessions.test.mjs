/**
 * `/project-room/purge-sessions` 冒烟（2026-11-12 用户令「这些幽灵对话就不能直接删掉吗」）。
 *
 * 这个端点的红线只有一条：**磁盘上还有目录的会话，一个都不许动**。
 * 所以测试用两组 id 对照：
 *   - 随机 uuid（保证磁盘上没有）= 幽灵 → 必须进 deleted
 *   - 从 `~/.dsh/sessions` 里现取一个真实存在的 = 真实会话 → 必须进 skipped
 * 再验：归档集合里只摘幽灵那条、日志真的落盘、空数组 400、GET 405。
 *
 * 跑法：`node test/purge-sessions.test.mjs`
 */

import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { join } from 'node:path';
import { randomUUID } from 'node:crypto';

import { apply } from '../index.js';

const ok = [];
const bad = [];
const check = (label, cond, extra = '') => (cond ? ok : bad).push(`${label}${extra ? ' — ' + extra : ''}`);

// ── 找一个磁盘上真实存在的会话 id（裸 uuid）──
const uuidRe = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const sessionsRoot = join(homedir(), '.dsh', 'sessions');
let aliveId = '';
try {
  for (const ws of readdirSync(sessionsRoot)) {
    let entries = [];
    try { entries = readdirSync(join(sessionsRoot, ws)); } catch { continue; }
    for (const name of entries) {
      const bare = String(name).replace(/^session-/, '').toLowerCase();
      if (uuidRe.test(bare)) { aliveId = bare; break; }
    }
    if (aliveId) break;
  }
} catch { /* 没有会话目录也不影响：跳过用例会空转 */ }

const ghostId = randomUUID();

// ── 桩：Host 上下文 + 路由表 ──
const routes = new Map();
const unarchived = [];
const registry = {
  archivedSessionIds: [ghostId, aliveId || 'unused'],
  list: () => [],
  async unarchiveSession(id) { unarchived.push(id); },
};
const hubObj = {
  webServer: {
    register: (route) => { routes.set(route.path, route.handler); return () => {}; },
  },
  get: (name) => (name === 'workspaceRegistry' ? registry : undefined),
  effect: (fn) => { const dispose = fn(); return typeof dispose === 'function' ? dispose : () => {}; },
};
const ctx = { inject: (deps, cb) => cb(hubObj) };
const rootDir = mkdtempSync(join(tmpdir(), 'project-room-purge-'));

apply(ctx, { rootDir });
const handler = routes.get('/project-room/purge-sessions');
check('注册了 /project-room/purge-sessions', typeof handler === 'function');

const call = async (method, body) => {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = {
    method,
    url: '/project-room/purge-sessions',
    [Symbol.asyncIterator]: async function* () { for (const chunk of chunks) yield chunk; },
  };
  let status = 0;
  let payload = null;
  const res = {
    writeHead: (code) => { status = code; },
    end: (text) => { try { payload = JSON.parse(String(text)); } catch { payload = String(text); } },
  };
  await handler(req, res);
  return { status, payload };
};

// ── 用例 ──
{
  const { status, payload } = await call('POST', { sessionIds: [ghostId, `session-${ghostId}`, aliveId] });
  check('幽灵 + 真实会话混合：HTTP 200 且 ok', status === 200 && payload && payload.ok === true, JSON.stringify(payload));
  // `session-` 前缀形态是同一个会话（裸 uuid 比对），不能算两条
  check('幽灵进 deleted（前缀形态去重合并）', JSON.stringify(payload.deleted) === JSON.stringify([ghostId]), JSON.stringify(payload.deleted));
  check('磁盘上还在的会话进 skipped', aliveId ? payload.skipped.includes(aliveId) : payload.skipped.length === 0, JSON.stringify(payload.skipped));
  check('只摘掉了幽灵的归档记录', unarchived.length === 1 && unarchived[0] === ghostId, JSON.stringify(unarchived));
  check('真实会话的归档记录没被动', registry.archivedSessionIds.includes(aliveId), JSON.stringify(registry.archivedSessionIds));
  check('回报 archivedRemoved=1', payload.archivedRemoved === 1, String(payload.archivedRemoved));
  const logPath = join(rootDir, 'deleted-sessions.log');
  check('删除日志落盘到 <root>/deleted-sessions.log',
    existsSync(logPath) && readFileSync(logPath, 'utf8').includes(ghostId), logPath);
}

{
  const { status, payload } = await call('POST', { sessionIds: [] });
  check('空数组 → 400', status === 400 && payload && payload.ok === false, JSON.stringify(payload));
}

{
  const { status } = await call('GET');
  check('GET → 405', status === 405, String(status));
}

// ── 结果 ──
try { rmSync(rootDir, { recursive: true, force: true }); } catch { /* ignore */ }
for (const line of ok) console.log('  ✓', line);
for (const line of bad) console.log('  ✗', line);
console.log(`\n  ${bad.length === 0 ? 'PURGE PASS' : 'PURGE FAIL'} (${ok.length} 通过 / ${bad.length} 失败)`);
process.exit(bad.length === 0 ? 0 : 1);