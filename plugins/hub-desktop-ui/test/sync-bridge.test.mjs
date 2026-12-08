/**
 * dsh-sync-bridge 离线测试：用假的 ctx（不启动 DSH）验证路由语义。
 * 跑法：node dsh/plugins/hub-desktop-ui/test/sync-bridge.test.mjs
 */
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { scanConversation, startSyncBridge } from '../lib/sync-bridge.js';

const TOKEN = 'test-token-0123456789abcdef';
let failures = 0;
function check(name, condition, extra = '') {
  if (condition) {
    console.log(`PASS  ${name}`);
  } else {
    failures += 1;
    console.log(`FAIL  ${name}${extra ? `  (${extra})` : ''}`);
  }
}

// ---------- 假 Host 服务 ----------
const noticeEvent = {
  id: 'e2',
  type: 'user/message',
  time: 2,
  data: { message: { role: 'user', source: { kind: 'plugin:hub-desktop-ui' }, content: [{ type: 'text', text: '【任务】不该出现在消息流' }] } },
};
const liveEvents = [
  { id: 'e1', type: 'user/message', time: 1, data: { message: { role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: '第一条' }] } } },
  noticeEvent,
  { id: 'e3', type: 'assistant/message', time: 3, data: { message: { role: 'assistant', content: [{ type: 'text', text: '收到\n继续' }] } } },
  // 压缩形态（磁盘持久化的真实样子，2026-10-20 实测）：assistant/message 的 data 为空，
  // 正文在 assistant/chunk 的 block-end / text-chunks 里，按 turn:step 重建。
  { type: 'assistant/chunk', seq: 10, data: { turn: 2, step: 1, chunk: { type: 'block-start', index: 0, blockType: 'reasoning' } } },
  { type: 'reasoning-chunks', seq0: 11, data: { turn: 2, step: 1, index: 0, texts: ['想', '一下'] } },
  { type: 'assistant/chunk', seq: 12, data: { turn: 2, step: 1, chunk: { type: 'block-end', index: 0, block: { type: 'reasoning', text: '想一下' } } } },
  { type: 'assistant/chunk', seq: 13, data: { turn: 2, step: 1, chunk: { type: 'block-start', index: 1, blockType: 'text' } } },
  { type: 'text-chunks', seq0: 14, data: { turn: 2, step: 1, index: 1, texts: ['FULL', '_ACCESS', '_OK'] } },
  { type: 'assistant/chunk', seq: 15, data: { turn: 2, step: 1, chunk: { type: 'block-end', index: 1, block: { type: 'text', text: 'FULL_ACCESS_OK' } } } },
  { id: 'e4', type: 'assistant/message', time: 4, data: {}, sourceEventSeqs: [10, 11, 12, 13, 14, 15] },
  // 执行过程：思考步 + 工具调用（成功）+ 工具调用（报错），手机端「执行过程」展开要看这些
  // （必须排在 turn 2 的事件里，否则会污染最后一步的 streaming 判定）
  { type: 'step/start', data: { turn: 2, step: 1 } },
  { type: 'tool/call', seq: 30, time: 1000, data: { turn: 2, callId: 'c-ok', name: 'read', arguments: { path: 'a.md' } } },
  { type: 'tool/result', seq: 31, time: 2200, data: { callId: 'c-ok', brief: '文件内容', message: { content: [{ type: 'text', text: '文件内容' }] } } },
  { type: 'tool/call', seq: 32, time: 3000, data: { turn: 2, callId: 'c-err', name: 'web_search', args: 'query=abc' } },
  { type: 'tool/result', seq: 33, time: 33000, data: { callId: 'c-err', message: { isError: true, content: [{ type: 'text', text: 'Error: 搜索超时（30000ms）' }] } } },
  // 开放步骤（agent 还在生成）：没有闭合的 assistant/message → 只出现在 streaming 预览里
  { type: 'assistant/chunk', seq: 20, data: { turn: 3, step: 1, chunk: { type: 'block-start', index: 0, blockType: 'text' } } },
  { type: 'text-chunks', seq0: 21, data: { turn: 3, step: 1, index: 0, texts: ['正在', '生成'] } },
];
const coldEvents = [
  { id: 'c1', type: 'user/message', time: 9, data: { message: { role: 'user', source: { kind: 'user' }, content: [{ type: 'text', text: '冷会话消息' }] } } },
];

const titles = { s1: '应用开发 · DSH sync工程师', s2: '日常 · 我' };
const prompts = [];
const renames = [];
const archives = [];
const sessionsStore = new Map([
  ['s1', { id: 's1', events: liveEvents }],
]);
const inspectCalls = [];

const ctx = {
  get(name) {
    if (name === 'sessions') {
      return {
        get: (id) => sessionsStore.get(id),
        list: () => [...sessionsStore.values()],
      };
    }
    if (name === 'sessionController') {
      return {
        list: () => [
          { sessionId: 's1', projections: { values: { title: titles.s1 } }, lastActivity: 100 },
          { sessionId: 's2', projections: { values: { title: titles.s2 } }, lastActivity: 50 },
          { sessionId: 's4', projections: { values: { title: '内部 subagent' } }, origin: 'subagent', lastActivity: 80 },
        ],
        prompt: async (payload) => { prompts.push(payload); },
        rename: async (payload) => { renames.push(payload); },
        create: async () => ({ sessionId: 's3' }),
        inspect: async (id) => { inspectCalls.push(id); return { entries: coldEvents }; },
        agents: {
          resolveAgent: async (id) => ({ agent: { session: { id } } }),
        },
      };
    }
    if (name === 'sessionTitle') {
      return { get: (session) => ({ title: titles[String(session && session.id)] || '' }) };
    }
    if (name === 'agents') {
      return { get: (id) => (id === 's1' ? { status: 'running' } : undefined) };
    }
    if (name === 'workspaceRegistry') {
      return {
        archiveSession: async (id, opts) => { archives.push({ id, opts, kind: 'archive' }); },
        unarchiveSession: async (id) => { archives.push({ id, kind: 'restore' }); },
      };
    }
    return undefined;
  },
};

// ---------- 临时 repo root ----------
const root = mkdtempSync(join(tmpdir(), 'sync-bridge-test-'));
// 临时 $DSH_HOME：projcache / workspace.json 都指到这里，避免把本机真实会话吸进断言
const fakeDshHome = mkdtempSync(join(tmpdir(), 'sync-bridge-dshhome-'));
process.env.DSH_SYNC_DSH_HOME = fakeDshHome;
mkdirSync(join(fakeDshHome, 'storages', 'session_projcache', 'sessions'), { recursive: true });
mkdirSync(join(root, '.hub', 'projects', '应用开发'), { recursive: true });
writeFileSync(join(root, '.hub', 'projects', '应用开发', 'board.md'), '# 公共看板 · 应用开发\n\n## 项目目标\n测试用\n', 'utf8');
// 头像登记（与真实 tasks.json 同构；分身「成员｜任务」继承父头像）
writeFileSync(join(root, '.hub', 'projects', '应用开发', 'tasks.json'), JSON.stringify({ tasks: [], avatars: { 'DSH sync工程师': '🔧', 'DSH工程师': '🛠️' } }), 'utf8');

// ---------- 启动 ----------
const bridge = startSyncBridge(ctx, { root, host: '127.0.0.1', ports: [18991, 18992], token: TOKEN });
const port = await bridge.whenReady;
const base = `http://127.0.0.1:${port}`;
const call = async (method, path, body) => {
  const res = await fetch(base + path, {
    method,
    headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { 'content-type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  return { status: res.status, json: await res.json() };
};

// 1. 无 token → 401
{
  const res = await fetch(`${base}/sync/health`);
  check('无 token 返回 401', res.status === 401, `got ${res.status}`);
}

// 2. health
{
  const { json } = await call('GET', '/sync/health');
  check('health ok', json.ok === true && json.service === 'dsh-sync-bridge');
}

// 3. projects：目录 ∪ 会话前缀去重
{
  const { json } = await call('GET', '/sync/projects');
  const names = (json.items || []).map((item) => item.name);
  check('projects 含 应用开发 与 日常', names.includes('应用开发') && names.includes('日常'), names.join(','));
  const app = (json.items || []).find((item) => item.name === '应用开发');
  check('projects 统计 running=1 / sessions=1', app && app.sessions === 1 && app.running === 1, JSON.stringify(app));
  check('projects 标记 board 存在', app && app.board === true);
  const chip = app && app.members ? app.members.find((m) => m.member === 'DSH sync工程师') : undefined;
  // 2026-10-23 用户令：avatars 单独登记已废弃——tasks.json 里故意写 🔥，验证被忽略、只用统一表 🌐
  check('projects members 带 avatar/sessionId/running（统一表，忽略 tasks.json 登记）', chip && chip.avatar === '🌐' && chip.sessionId === 's1' && chip.running === true, JSON.stringify(app && app.members));
}

// 4. sessions 过滤
{
  const { json } = await call('GET', '/sync/sessions?project=' + encodeURIComponent('应用开发'));
  check('sessions?project 只返回 1 条', json.items.length === 1 && json.items[0].sessionId === 's1');
  check('sessions 行字段齐（project/member/running）',
    json.items[0].project === '应用开发' && json.items[0].member === 'DSH sync工程师' && json.items[0].running === true,
    JSON.stringify(json.items[0]));
  const all = await call('GET', '/sync/sessions');
  check('sessions 默认隐藏分身（2 条 / total 3）', all.json.items.length === 2 && all.json.total === 3, JSON.stringify(all.json.items.map((i) => i.sessionId)));
  const withSubs = await call('GET', '/sync/sessions?all=1');
  check('sessions ?all=1 带出分身（3 条 / total 3）', withSubs.json.items.length === 3 && withSubs.json.total === 3, JSON.stringify(withSubs.json.items.map((i) => i.sessionId)));
}

// 5. messages：过滤插件 notice，保留多行正文，压缩形态重建 agent 文本
{
  const { json } = await call('GET', '/sync/messages?session=s1');
  check('messages 过滤 notice 后 3 条', json.items.length === 3 && json.total === 3, JSON.stringify(json.items));
  check('messages 保留换行正文', json.items[1].text === '收到\n继续', JSON.stringify(json.items[1].text));
  check('压缩形态重建 agent 文本（block-end 覆盖不翻倍）', json.items[2].role === 'agent' && json.items[2].text === 'FULL_ACCESS_OK', JSON.stringify(json.items[2]));
  check('messages 带 running', json.running === true);
  check('开放步骤进 streaming 预览而不进 items', json.streaming === '正在生成', JSON.stringify(json.streaming));
  // 执行过程（think + tool + 报错）：手机端「执行过程」数据源
  const steps = json.steps || [];
  const toolSteps = steps.filter((s) => s.kind === 'tool');
  check('steps 带出工具步（2 条）', toolSteps.length === 2, JSON.stringify(steps));
  check('工具步带图标/参数摘要', toolSteps[0].icon === '📖' && toolSteps[0].detail.includes('a.md'), JSON.stringify(toolSteps[0]));
  check('工具步带回耗时', toolSteps[0].ms === 1200 && toolSteps[0].running === false, JSON.stringify(toolSteps[0]));
  check('失败工具步标 error 并带输出', toolSteps[1].error === true && toolSteps[1].output.includes('搜索超时'), JSON.stringify(toolSteps[1]));
  check('思考步带 reasoning 正文', steps.some((s) => s.kind === 'llm' && s.detail.includes('想一下')), JSON.stringify(steps.filter((s) => s.kind === 'llm')));
}

// 6. since 增量
{
  const { json } = await call('GET', '/sync/messages?session=s1&since=3');
  check('since=3 返回 0 条', json.items.length === 0 && json.total === 3);
  const older = await call('GET', '/sync/messages?session=s1&since=1');
  check('since=1 返回后 2 条', older.json.items.length === 2 && older.json.items[0].seq === 1 && older.json.items[1].seq === 2);
  const overrun = await call('GET', '/sync/messages?session=s1&since=99');
  check('since 超界（历史回缩）回退全量尾部', overrun.json.items.length === 3 && overrun.json.total === 3, JSON.stringify(overrun.json.items.length));
}

// 7. 冷会话走 inspect（空闲 → streaming 必须为空）
{
  const { json } = await call('GET', '/sync/messages?session=' + encodeURIComponent('日常 · 我'));
  check('冷会话按标题解析并走 inspect', json.ok === true && json.items.length === 1 && inspectCalls.length >= 1, JSON.stringify(json));
  check('空闲会话 streaming 为空', json.streaming === '' && json.running === false, JSON.stringify(json.streaming));
}

// 8. prompt
{
  const { json } = await call('POST', '/sync/prompt', { session: 's1', text: '跑一下测试\n第二行' });
  check('prompt ok', json.ok === true && json.sessionId === 's1');
  check('prompt 透传正文与 mode=queue', prompts.length === 1 && prompts[0].content[0].text === '跑一下测试\n第二行' && prompts[0].mode === 'queue', JSON.stringify(prompts[0]));
  check('prompt 带 requestId', typeof prompts[0].requestId === 'string' && prompts[0].requestId.length > 8);
  const bad = await call('POST', '/sync/prompt', { session: 's1', text: '   ' });
  check('空 text 拒绝', bad.json.ok === false);
}

// 9. 建会话
{
  const { json } = await call('POST', '/sync/session', { title: '测试 · 新建', text: '开场白' });
  check('create 返回 s3', json.ok === true && json.sessionId === 's3');
  check('create 自动 rename', renames.length === 1 && renames[0].title === '测试 · 新建');
  check('create 带首条消息', prompts.length === 2 && prompts[1].sessionId === 's3');
}

// 10. rename / archive
{
  const r = await call('POST', '/sync/rename', { session: 's1', title: '应用开发 · 新名字' });
  check('rename ok', r.json.ok === true && renames.length === 2);
  const a = await call('POST', '/sync/archive', { session: 's1' });
  check('archive ok', a.json.ok === true && archives[0].kind === 'archive');
  const u = await call('POST', '/sync/archive', { session: 's1', restore: true });
  check('restore ok', u.json.ok === true && archives[1].kind === 'restore' && u.json.archived === false);
}

// 11. board
{
  const { json } = await call('GET', '/sync/board?project=' + encodeURIComponent('应用开发'));
  check('board 读到内容', json.ok === true && json.text.includes('项目目标'));
  const missing = await call('GET', '/sync/board?project=不存在');
  check('board 不存在时 ok=false', missing.json.ok === false);
}

// 12. 未知路由
{
  const { status, json } = await call('GET', '/sync/nope');
  check('未知路由 404', status === 404 && json.ok === false);
}

// 13. 冷会话底册（projcache 补齐）+ 归档过滤
//     DSH 重启后 controller.list() 只含「本次启动后碰过」的会话，其余会话只剩 projcache 投影；
//     桌面侧栏读 GUI 完整存储，手机端必须补齐，否则项目会缺一大半（2026-10-21 实测 165 条只回 7 条）。
{
  const dir = join(fakeDshHome, 'storages', 'session_projcache', 'sessions');
  const writeCache = (id, title) => writeFileSync(
    join(dir, `${id}.json`),
    JSON.stringify({ record: { rows: { title: { val: title }, sessionListMetadata: { val: { lastPromptAt: Date.now() } } } } }),
    'utf8',
  );
  writeCache('cold-1', '冷项目 · 冷成员');
  writeCache('gone-1', '归档项目 · 归档成员');
  writeFileSync(
    join(fakeDshHome, 'storages', 'workspace.json'),
    JSON.stringify({ global: { archivedSessionIds: ['gone-1'] } }),
    'utf8',
  );

  const sessions = (await call('GET', '/sync/sessions')).json.items.map((row) => row.sessionId);
  check('projcache 冷会话被补齐', sessions.includes('cold-1'), JSON.stringify(sessions.slice(0, 4)));
  check('归档会话被过滤', !sessions.includes('gone-1'));
  const names = (await call('GET', '/sync/projects')).json.items.map((row) => row.name);
  check('冷会话所属项目出现在 projects', names.includes('冷项目'), JSON.stringify(names.slice(0, 6)));
}

bridge.close();

// 14. 思考正文来源：assistant/message.content 里的 reasoning 块（此前只取 text 块 → 手机上「思考」永远空白）
{
  const events = [
    { type: 'step/start', time: 1000, data: { turn: 1, step: 1 } },
    {
      type: 'assistant/message',
      time: 5000,
      data: {
        message: {
          role: 'assistant',
          content: [
            { type: 'reasoning', text: '先读记忆再动手' },
            { type: 'tool-call', id: 'c1', name: 'read', arguments: '{"file_path":"a.md"}' },
            { type: 'text', text: '好' },
          ],
        },
      },
    },
    { type: 'step/end', time: 6000, data: { turn: 1, step: 1 } },
  ];
  const scan = scanConversation(events);
  const llm = scan.steps.find((row) => row.kind === 'llm');
  check('思考步正文取 reasoning 块', Boolean(llm && llm.detail.includes('先读记忆')), JSON.stringify(llm));
  check('思考步按 step/end 计耗时', Boolean(llm && llm.ms === 5000), JSON.stringify(llm && llm.ms));
  check('思考步已收口（running=false）', Boolean(llm && llm.running === false), JSON.stringify(llm && llm.running));
}

console.log(failures === 0 ? '\nALL PASS' : `\n${failures} FAILED`);
process.exit(failures === 0 ? 0 : 1);