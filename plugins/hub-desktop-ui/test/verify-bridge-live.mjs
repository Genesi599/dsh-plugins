/**
 * 重启 DSH 后的一键实测：按 README 的冒烟顺序打真桥（读 ~/.dsh/sync-token.txt）。
 * 跑法：node dsh/plugins/hub-desktop-ui/test/verify-bridge-live.mjs [host] [port]
 * 默认 127.0.0.1 8900。全绿说明桥在真 Host 上加载成功、核心读路径可用。
 */
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

const host = process.argv[2] || '127.0.0.1';
const port = Number(process.argv[3] || 8900);
const token = readFileSync(join(process.env.USERPROFILE || homedir(), '.dsh', 'sync-token.txt'), 'utf8').trim();

const base = `http://${host}:${port}`;
let failures = 0;

async function call(method, path, body) {
  const res = await fetch(base + path, {
    method,
    headers: { authorization: `Bearer ${token}`, ...(body ? { 'content-type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let json;
  try { json = JSON.parse(text); } catch { json = { ok: false, error: `non-json (${res.status}): ${text.slice(0, 120)}` }; }
  return { status: res.status, json };
}

function check(name, ok, extra = '') {
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${extra ? `  (${extra})` : ''}`);
  if (!ok) failures += 1;
}

// 1. 未带 token → 401（鉴权真的开着）
{
  const res = await fetch(`${base}/sync/health`);
  check('无 token 401', res.status === 401, `got ${res.status}`);
}

// 2. health
{
  const { json } = await call('GET', '/sync/health');
  check('health', json.ok === true && json.service === 'dsh-sync-bridge', JSON.stringify(json));
}

// 3. projects / sessions
{
  const projects = await call('GET', '/sync/projects');
  check('projects', projects.json.ok === true && Array.isArray(projects.json.items), `count=${(projects.json.items || []).length}`);
  const sessions = await call('GET', '/sync/sessions');
  const items = sessions.json.items || [];
  check('sessions（默认无分身）', sessions.json.ok === true && items.every((s) => !s.subagent), `count=${items.length}`);
  const withSubs = await call('GET', '/sync/sessions?all=1');
  check('sessions ?all=1', (withSubs.json.items || []).length >= items.length, `all=${(withSubs.json.items || []).length}`);
}

// 4. 取第一条会话读消息（只读，不发）
{
  const sessions = await call('GET', '/sync/sessions');
  const first = (sessions.json.items || [])[0];
  if (!first) {
    check('messages（无会话可读，跳过）', true);
  } else {
    const key = encodeURIComponent(first.sessionId);
    const page = await call('GET', `/sync/messages?session=${key}&limit=30`);
    check(`messages @ ${first.title}`, page.json.ok === true && Array.isArray(page.json.items), `items=${(page.json.items || []).length} total=${page.json.total} running=${page.json.running}`);
    const again = await call('GET', `/sync/messages?session=${key}&since=${page.json.total}`);
    check('messages 增量为空', again.json.ok === true && (again.json.items || []).length === 0);
  }
}

console.log(failures === 0 ? '\nLIVE ALL PASS' : `\n${failures} FAILED`);
process.exit(failures === 0 ? 0 : 1);