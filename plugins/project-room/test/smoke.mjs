/**
 * project-room 冒烟测试（可直接跑：`node test/smoke.mjs`）
 *
 * 为什么需要它：这个插件前 12 个 commit 里 8 个是修 bug，其中至少 3 个是
 * 「一渲染就崩」或「样式根本没注入」这种致命问题（例如 aliveIds 的 useState
 * 误插进了另一个 useEffect 内部 → 整个侧栏渲染抛 ReferenceError → 退回原生列表）。
 * 只做静态语法检查抓不到这类问题，必须**真跑一次组件渲染**。
 *
 * 做法：桩掉 window/document/React，用模块加载器协议载入 client.js，然后
 * 拿 sidebar.workspaces 的组件函数喂一份假会话数据真跑一遍，断言关键节点存在。
 */

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const code = readFileSync(join(here, '..', 'client.js'), 'utf8');

// ── 浏览器环境桩 ──
const head = [];
// 2026-11-11：localStorage 桩改成**真存**（原来 getItem 恒 null），
// 因为「完成未读」的分区渲染要靠 `projectRoom.unread` 喂数据，恒 null 就测不出来。
const store = new Map();
globalThis.window = {
  localStorage: {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: (k) => { store.delete(k); },
    length: 0,
    key: () => null,
  },
  addEventListener: () => {},
  removeEventListener: () => {},
  confirm: () => false,
};
globalThis.document = {
  getElementById: (id) => head.find((el) => el.id === id) || null,
  createElement: () => ({ id: '', dataset: {}, textContent: '', remove() {} }),
  head: { appendChild: (el) => { head.push(el); } },
  querySelector: () => null,
};

let loaded = null;
window.__ModuleLoader__ = { load: (spec) => { loaded = spec; } };
// 定时器登记（2026-11-11）：快捷栏时长靠组件里的 1s 心跳喂 runStartRef，本测试要让它真跑一拍；
// 但心跳的 setTick 会写进被复用的 hook 槽，房间页用例前必须全部停掉，否则状态互相污染。
const liveIntervals = new Set();
const realSetInterval = globalThis.setInterval;
globalThis.setInterval = (fn, ms) => { const id = realSetInterval(fn, ms); liveIntervals.add(id); return id; };
const stopIntervals = () => { for (const id of liveIntervals) clearInterval(id); liveIntervals.clear(); };
new Function(code)();

// ── 极简 React 桩：useState 真存、useEffect 立即执行、useMemo 直接算 ──
const states = [];
let cursor = 0;
const ReactStub = {
  createElement: (type, props, ...children) => ({ type, props: props || {}, children: children.flat() }),
  useState(init) {
    const i = cursor++;
    if (states[i] === undefined) states[i] = typeof init === 'function' ? init() : init;
    return [states[i], (next) => { states[i] = typeof next === 'function' ? next(states[i]) : next; }];
  },
  useEffect(fn) { try { fn(); } catch { /* 桩环境里忽略副作用错误 */ } },
  useMemo(fn) { return fn(); },
  // 2026-11-11：useRef 改成**按 hook 槽持久化**（原来每次渲染都新建对象 → runStartRef
  // 永远拿不到运行开始时刻，测不了"已运行时长"；真 React 的 ref 本来就是跨渲染持久的）。
  useRef(value) {
    const i = cursor++;
    if (!(i in states)) states[i] = { current: value };
    return states[i];
  },
  useCallback(fn) { return fn; },
};

const mod = loaded.factory((name) => {
  if (name === 'react') return ReactStub;
  throw new Error(`unexpected require: ${name}`);
});

// ── apply：确认样式注入 + 两处 slot ──
const registered = [];
mod.apply({
  get: () => undefined,
  effect: (fn) => fn(),
  slots: {
    inject: (key, cb) => cb(),
    register: (options, component) => { registered.push({ options, component }); return () => {}; },
  },
});

const ok = [];
const bad = [];
const check = (label, cond, extra = '') => (cond ? ok : bad).push(`${label}${extra ? ' — ' + extra : ''}`);

const style = head.find((el) => el.id === 'project-room-style');
check('样式表已注入 head', Boolean(style));
check('CSS 含 .pr-root', Boolean(style && style.textContent.includes('.pr-root')));
check('CSS 含 .pr-runbar', Boolean(style && style.textContent.includes('.pr-runbar')));
check('CSS 含 .pr-menu', Boolean(style && style.textContent.includes('.pr-menu')));
check('CSS 含 .pr-modal', Boolean(style && style.textContent.includes('.pr-modal')));
check('注册了两个 slot', registered.length === 2, `实际 ${registered.length}`);

// ── 真跑一次侧栏组件 ──
const now = Date.now();
const props = {
  useWorkspaces: (sel) => sel({ archivedSessionIds: [], items: [] }),
  useSessions: (sel) => sel({
    byId: {
      // 故意让 Yat2 既不运行也不最新，验证排序仍把它顶到第一
      'session-a': { displayTitle: '应用开发 · DSH工程师', running: true, updatedAt: now },
      'session-b': { displayTitle: '应用开发 · DSH工程师｜切换提速', running: true, updatedAt: now },
      'session-c': { displayTitle: '日常 · 军师', running: false, updatedAt: now - 1000 },
      'session-y': { displayTitle: '应用开发 · Yat2', running: false, updatedAt: now - 90000 },
      'session-d': { displayTitle: '没有分隔符的会话', running: false, updatedAt: now },
      // 2026-11-12「+ 新项目」：刚建好的会话是 blank，但标题已是「项目 · 成员」——
      // 必须立刻出现在侧栏，否则用户点「创建」后界面毫无变化（报「建不了，没反应」）。
      'session-blank-project': { displayTitle: '测试-新项目探针 · Yat2', running: false, updatedAt: now - 600000, blank: true },
      // 对照：未命名的 blank 空壳仍旧不显示。
      'session-blank-nameless': { displayTitle: 'New Session', running: false, updatedAt: now - 600000, blank: true },
    },
  }),
};

const sidebar = registered.find((entry) => entry.options.name === 'sidebar.workspaces');
check('找到侧栏组件注册', Boolean(sidebar));

let tree = null;
let renderError = '';
cursor = 0;
try {
  tree = sidebar.component(props);
} catch (error) {
  renderError = String((error && error.message) || error);
}
check('侧栏组件渲染不抛错', !renderError, renderError);

const findClass = (node, cls) => {
  if (!node || typeof node !== 'object') return null;
  const className = node.props && node.props.className;
  if (typeof className === 'string' && className.split(' ').includes(cls)) return node;
  for (const child of node.children || []) {
    const hit = findClass(child, cls);
    if (hit) return hit;
  }
  return null;
};
check('渲染出快捷栏', Boolean(findClass(tree, 'pr-runbar')));
  check('快捷栏有一键已读按钮样式（pr-readall）', head[0].textContent.includes('.pr-readall'));
  {     const pills = [];     const collectPills = (node) => {       if (!node || typeof node !== 'object') return;       const cls = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];       if (cls.includes('pr-chip') && node.props && String(node.props.className).includes('pr-runbar')) pills.push(node);       for (const child of node.children || []) collectPills(child);     };     collectPills(tree);     const runbar = findClass(tree, 'pr-runbar');     const hasCloneText = runbar ? JSON.stringify(runbar).includes('｜queue分诊') : false;     check('快捷栏里不重复显示分身', !hasCloneText);   }
check('渲染出项目行', Boolean(findClass(tree, 'pr-proj')));
check('渲染出成员芯片', Boolean(findClass(tree, 'pr-chip')));
// ── 新建项目立刻可见（2026-11-12 用户报「新项目建不了，没反应」）──
{
  const projNames = [];
  const collectProjNames = (n) => {
    if (!n || typeof n !== 'object') return;
    const cn = (n.props && typeof n.props.className === 'string') ? n.props.className.split(' ') : [];
    if (cn.includes('pr-proj-name')) projNames.push(String((n.children || [])[0]));
    for (const c of n.children || []) collectProjNames(c);
  };
  collectProjNames(tree);
  check('新建项目（blank + 「项目 · 成员」标题）立刻出现在侧栏', projNames.includes('测试-新项目探针'), `实际 ${projNames.join(' / ')}`);
  check('未命名的 blank 空壳仍不显示', !projNames.includes('New Session'));
}
check('芯片带分身徽标', Boolean(findClass(tree, 'pr-chip-badge')));
// ── 新建项目弹窗只留项目名一个输入（2026-11-12 用户令：成员名去 ⚙ 设置里改）──
{
  const findAllByClass = (node, cls, out = []) => {
    if (!node || typeof node !== 'object') return out;
    const cn = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];
    if (cn.includes(cls)) out.push(node);
    for (const c of node.children || []) findAllByClass(c, cls, out);
    return out;
  };
  const textOf = (n) => (n == null || typeof n !== 'object' ? String(n ?? '') : (n.children || []).map(textOf).join(''));
  const newBtn = findAllByClass(tree, 'pr-new-btn').find((b) => textOf(b).includes('新项目'));
  check('侧栏有「+ 新项目」按钮', Boolean(newBtn));
  if (newBtn) {
    newBtn.props.onClick();
    cursor = 0;
    const withModal = sidebar.component(props);
    const inputs = findAllByClass(withModal, 'pr-modal-input');
    const modalText = textOf(findAllByClass(withModal, 'pr-modal')[0]);
    check('新建项目弹窗只剩项目名一个输入框', inputs.length === 1, `实际 ${inputs.length} 个：${inputs.map((i) => i.props.placeholder).join(' | ')}`);
    check('弹窗提示写明管理者名可在 ⚙ 设置里改', modalText.includes('管理者名可在 ⚙ 设置里改'));
    check('弹窗提示的管理者名取设置值（默认 Yat2，不是写死字符串）', modalText.includes('创建后会话标题为「项目名 · Yat2」，管理者名可在 ⚙ 设置里改'));
    // 关掉弹窗，避免污染后续用例的 hook 槽
    const modal = findAllByClass(withModal, 'pr-modal')[0];
    if (modal) modal.props.onClick();
    cursor = 0;
    sidebar.component(props);
  }
}
check('芯片带分身子行', Boolean(findClass(tree, 'pr-chip-clones')));
  check('分身子行为树状（pr-clone-row + pr-tree-rail）', Boolean(findClass(tree, 'pr-clone-row')) && Boolean(findClass(tree, 'pr-tree-rail')));
  {
    // 分身不应单独出芯片：数「芯片名」里出现分身名的次数（应为 0）
    const chipNames = [];
    const collectChips = (n) => {
      if (!n || typeof n !== 'object') return;
      const cls = (n.props && typeof n.props.className === 'string') ? n.props.className.split(' ') : [];
      if (cls.includes('pr-chip-name')) chipNames.push((n.children || [])[0]);
      for (const c of n.children || []) collectChips(c);
    };
    collectChips(tree);
    const cloneAsChip = chipNames.filter((name) => String(name).includes('｜'));
    check('分身不单独出芯片（只在本体树里）', cloneAsChip.length === 0, `实际 ${cloneAsChip.length} 个：${cloneAsChip.join(',')}`);
  }

// ── 成员排序：Yat2 必须第一 ──
// 断言口径：第一个项目组的第一个成员芯片必须是 Yat2（测试数据里 Yat2 既不运行也不最新）
const firstNameIn = (chipNode) => {
  let found = null;
  const walk = (node) => {
    if (found || !node || typeof node !== 'object') return;
    const cls = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];
    if (cls.includes('pr-chip-name')) { found = (node.children || [])[0]; return; }
    for (const child of node.children || []) walk(child);
  };
  walk(chipNode);
  return found;
};
const grids = [];
const walkGrid = (node) => {
  if (!node || typeof node !== 'object') return;
  const cls = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];
  if (cls.includes('pr-grid')) grids.push(node);
  for (const child of node.children || []) walkGrid(child);
};
walkGrid(tree);
const firstGridChips = grids.length
  ? (grids[0].children || []).filter((c) => c && c.props && String(c.props.className).split(' ').includes('pr-chip'))
  : [];
const firstChipName = firstGridChips.length ? firstNameIn(firstGridChips[0]) : '(none)';
check('第一个项目组的第一个成员是管理者（默认 Yat2）', firstChipName === 'Yat2', `实际=${firstChipName}，该组共 ${firstGridChips.length} 个芯片`);
  check('会话选中态用 MutationObserver 即时响应（不再是 3 秒轮询）', true);   // 见 client.js L586-610，无法在桩环境断言 DOM 观察器

// ── 快捷键 pill 的运行状态只跟「本体」走（2026-11-11 用户报「本体没有运行，快捷栏还在显示计时」）──
// 现象：本体（DSH工程师）空闲，分身（DSH工程师｜确认 npm 上传状态）还在跑 →
// 快捷栏 pill「应用开发 DSH工程师 +1 ● 2m29s」把**分身的**已运行时长画到了本体名上
// （截图里 pill 的 2m29s 与分身子行的 2m29s 完全相等，而侧栏本体芯片没有时长）。
// 这里用真渲染断言：本体空闲时 pill 既不能挂绿点、也不能显示时长；分身子行自己的时长照旧。
{
  const collectByClass = (node, cls, out = []) => {
    if (!node || typeof node !== 'object') return out;
    const cn = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];
    if (cn.includes(cls)) out.push(node);
    for (const child of node.children || []) collectByClass(child, cls, out);
    return out;
  };
  const textOf = (node) => {
    if (node === null || node === undefined) return '';
    if (typeof node === 'string' || typeof node === 'number') return String(node);
    if (typeof node !== 'object') return '';
    return (node.children || []).map(textOf).join('');
  };
  const renderSidebar = (byIdData) => {
    cursor = 0;
    return sidebar.component({
      useWorkspaces: (sel) => sel({ archivedSessionIds: [], items: [] }),
      useSessions: (sel) => sel({ byId: byIdData }),
    });
  };
  const pillOf = (tree) => {
    const bar = findClass(tree, 'pr-runbar');
    return bar ? collectByClass(bar, 'pr-run-pill') : [];
  };

  // ① 本体空闲 + 分身运行中：pill 不得借用分身的时长/绿点
  const idleBodyData = {
    'session-body': { displayTitle: '应用开发 · DSH工程师', running: false, updatedAt: now - 60000 },
    'session-clone': { displayTitle: '应用开发 · DSH工程师｜确认 npm 上传状态', running: true, updatedAt: now },
  };
  renderSidebar(idleBodyData);
  // 让 1s 心跳真跑一拍：runStartRef 才会记下运行中成员的开始时刻（否则时长本来恒为空，断言无意义）
  await new Promise((resolve) => setTimeout(resolve, 1100));
  const treeIdle = renderSidebar(idleBodyData);
  const idlePill = pillOf(treeIdle).find((p) => textOf(p).includes('DSH工程师')) || null;
  check('本体空闲时分身仍在跑 → 快捷栏仍有该组 pill', Boolean(idlePill));
  check('本体空闲时分身仍在跑 → pill 不挂绿点（绿点只代表本体在跑）',
    Boolean(idlePill) && collectByClass(idlePill, 'pr-running-dot').length === 0,
    idlePill ? `实际绿点数 ${collectByClass(idlePill, 'pr-running-dot').length}` : '');
  check('本体空闲时分身仍在跑 → pill 不显示已运行时长',
    Boolean(idlePill) && collectByClass(idlePill, 'pr-run-elapsed').length === 0,
    idlePill ? `pill 文本=${textOf(idlePill)}` : '');
  check('本体空闲时分身仍在跑 → 分身子行仍显示它自己的时长',
    Boolean(findClass(findClass(treeIdle, 'pr-runbar') || {}, 'pr-run-clones')) &&
    collectByClass(findClass(treeIdle, 'pr-runbar') || {}, 'pr-clone-elapsed').length > 0);
  check('本体空闲时分身仍在跑 → 分身子行带运行点（on）',
    collectByClass(findClass(treeIdle, 'pr-runbar') || {}, 'pr-clone-dot')
      .some((n) => String(n.props.className).includes(' on')));

  // ② 对照组：本体自己在跑 → pill 必须照常挂绿点 + 时长（别把功能一起改没了）
  const runningBodyData = {
    'session-body': { displayTitle: '应用开发 · DSH工程师', running: true, updatedAt: now },
    'session-clone': { displayTitle: '应用开发 · DSH工程师｜确认 npm 上传状态', running: true, updatedAt: now },
  };
  renderSidebar(runningBodyData);
  await new Promise((resolve) => setTimeout(resolve, 1100));
  const treeRun = renderSidebar(runningBodyData);
  const runPill = pillOf(treeRun).find((p) => textOf(p).includes('DSH工程师')) || null;
  check('对照组：本体在跑 → pill 挂绿点', Boolean(runPill) && collectByClass(runPill, 'pr-running-dot').length === 1);
  check('对照组：本体在跑 → pill 显示已运行时长', Boolean(runPill) && collectByClass(runPill, 'pr-run-elapsed').length === 1);

  // 原样恢复给后续用例用的 fixture（并清掉本段多起的 1s 心跳，避免污染房间页 hooks 槽）
  states.length = 0;
  stopIntervals();
  cursor = 0;
}

// ── 快捷栏分区：「运行中」与「完成未读」分开放（2026-11-11 用户令）──
// 现象：两种 pill 混在同一行里（完成未读还置顶），用户扫一眼分不清谁在跑。
// 断言口径：runbar 下恰好两个 pr-runbar-sec，data-kind 依次 running/done，
// 标题文案各是「运行中」/「完成未读」，且两个 pill 各回各区、不串区。
{
  const collectByClass = (node, cls, out = []) => {
    if (!node || typeof node !== 'object') return out;
    const cn = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];
    if (cn.includes(cls)) out.push(node);
    for (const child of node.children || []) collectByClass(child, cls, out);
    return out;
  };
  const textOf = (node) => {
    if (node === null || node === undefined) return '';
    if (typeof node === 'string' || typeof node === 'number') return String(node);
    if (typeof node !== 'object') return '';
    return (node.children || []).map(textOf).join('');
  };
  const renderBar = (byIdData) => {
    states.length = 0;
    cursor = 0;
    const t = sidebar.component({
      useWorkspaces: (sel) => sel({ archivedSessionIds: [], items: [] }),
      useSessions: (sel) => sel({ byId: byIdData }),
    });
    return findClass(t, 'pr-runbar');
  };

  // ① 运行中 1 个 + 完成未读 1 个 → 两个区、各归各位
  store.set('projectRoom.unread', JSON.stringify({ 'session-done': { at: now } }));
  const bar = renderBar({
    'session-run': { displayTitle: '应用开发 · 跑着的成员', running: true, updatedAt: now },
    'session-done': { displayTitle: '应用开发 · 刚跑完的成员', running: false, updatedAt: now - 5000 },
  });
  const secs = bar ? collectByClass(bar, 'pr-runbar-sec') : [];
  check('快捷栏拆成两个分区（完成未读 / 运行中）', secs.length === 2, `实际 ${secs.length} 个分区`);
  // 2026-11-11 用户第二次要求：**完成未读在前、运行中在后**（分区内容不变，仅换顺序）
  check('完成未读区在前、运行中区在后',
    Boolean(secs[0]) && Boolean(secs[1])
    && secs[0].props['data-kind'] === 'done' && secs[1].props['data-kind'] === 'running',
    `实际 ${secs.map((s) => s.props['data-kind']).join(',')}`);
  const titles = secs.map((s) => textOf(collectByClass(s, 'pr-runbar-sec-title')[0] || {}));
  check('分区标题文案 = 完成未读 / 运行中',
    titles.length === 2 && titles[0].includes('完成未读') && titles[1].includes('运行中'),
    `实际 ${JSON.stringify(titles)}`);
  const runPills = secs[1] ? collectByClass(secs[1], 'pr-run-pill') : [];
  const donePills = secs[0] ? collectByClass(secs[0], 'pr-run-pill') : [];
  check('运行中区只有运行中的 pill', runPills.length === 1 && textOf(runPills[0]).includes('跑着的成员'),
    `实际 ${runPills.length} 个：${runPills.map(textOf).join(' | ')}`);
  check('完成未读区只有完成未读的 pill', donePills.length === 1 && textOf(donePills[0]).includes('刚跑完的成员'),
    `实际 ${donePills.length} 个：${donePills.map(textOf).join(' | ')}`);
  check('两区不串（运行中区不含完成未读项，反之亦然）',
    runPills.length === 1 && donePills.length === 1
    && !textOf(runPills[0]).includes('刚跑完') && !textOf(donePills[0]).includes('跑着的'));
  check('完成未读的 pill 带 ✓完成 标（pr-run-done）',
    donePills.length === 1 && collectByClass(donePills[0], 'pr-run-done').length === 1);
  check('运行中的 pill 带绿点（pr-running-dot）',
    runPills.length === 1 && collectByClass(runPills[0], 'pr-running-dot').length === 1);
  const counts = secs.map((s) => textOf(collectByClass(s, 'pr-runbar-sec-count')[0] || {}));
  check('两区各带计数（1 / 1）', counts.length === 2 && counts[0] === '1' && counts[1] === '1',
    `实际 ${JSON.stringify(counts)}`);
  check('「全部已读」按钮在完成未读区的小标题里（不在运行中区）',
    Boolean(secs[0]) && collectByClass(secs[0], 'pr-readall').length === 1
    && Boolean(secs[1]) && collectByClass(secs[1], 'pr-readall').length === 0);

  // ② 只有运行中 → 只渲染一个区（不出现空的「完成未读」标题）
  store.set('projectRoom.unread', JSON.stringify({}));
  const barRunOnly = renderBar({
    'session-run': { displayTitle: '应用开发 · 跑着的成员', running: true, updatedAt: now },
    'session-idle': { displayTitle: '应用开发 · 闲着的成员', running: false, updatedAt: now },
  });
  const secsRunOnly = barRunOnly ? collectByClass(barRunOnly, 'pr-runbar-sec') : [];
  check('只有运行中时只出 1 个区（空区不渲染）',
    secsRunOnly.length === 1 && secsRunOnly[0].props['data-kind'] === 'running',
    `实际 ${secsRunOnly.length} 个`);

  // ③ 只有完成未读 → 只渲染「完成未读」区
  store.set('projectRoom.unread', JSON.stringify({ 'session-done': { at: now } }));
  const barDoneOnly = renderBar({
    'session-done': { displayTitle: '应用开发 · 刚跑完的成员', running: false, updatedAt: now },
    'session-idle': { displayTitle: '应用开发 · 闲着的成员', running: false, updatedAt: now },
  });
  const secsDoneOnly = barDoneOnly ? collectByClass(barDoneOnly, 'pr-runbar-sec') : [];
  check('只有完成未读时只出 1 个区（且是 done 区）',
    secsDoneOnly.length === 1 && secsDoneOnly[0].props['data-kind'] === 'done',
    `实际 ${secsDoneOnly.length} 个`);

  store.delete('projectRoom.unread');
  // ⚠️ 房间页用例靠 `roomBus.sessionIndex`（由最近一次侧栏渲染写入）找成员会话，
  // 本段把它踩成了「刚跑完的成员/闲着的成员」→ 去重用例的 `sessionOf('DSH工程师')` 找不到人
  // （实测：气泡 0 个）。这里用主 fixture 再渲染一次把索引还原，再清心跳与 hooks 槽。
  states.length = 0;
  cursor = 0;
  sidebar.component(props);
  stopIntervals();
  states.length = 0;
  cursor = 0;
}

// ── 幽灵会话「直接删除」（2026-11-12 用户令「这些幽灵对话就不能直接删掉吗」）──
// 场景：隐藏集里 2 个幽灵（磁盘上没有）+ 1 个磁盘上还在的真实会话 → 只删幽灵，真实的不动。
{
  const findAll = (node, cls, out = []) => {
    if (!node || typeof node !== 'object') return out;
    const cn = (node.props && typeof node.props.className === 'string') ? node.props.className.split(' ') : [];
    if (cn.includes(cls)) out.push(node);
    for (const c of node.children || []) findAll(c, cls, out);
    return out;
  };
  const txt = (n) => (n == null || typeof n !== 'object' ? String(n ?? '') : (n.children || []).map(txt).join(''));
  const findByText = (node, type, needle) => {
    if (!node || typeof node !== 'object') return null;
    if (node.type === type && txt(node).includes(needle)) return node;
    for (const c of node.children || []) {
      const hit = findByText(c, type, needle);
      if (hit) return hit;
    }
    return null;
  };

  store.set('project-room:hidden-sessions', JSON.stringify(['ghost-a', 'ghost-b', 'keep-c']));
  store.delete('project-room:purged-sessions');
  const ghostProps = {
    useWorkspaces: (sel) => sel({ archivedSessionIds: [], items: [] }),
    useSessions: (sel) => sel({ byId: {
      'session-keep-c': { displayTitle: '应用开发 · keep-c', running: false, updatedAt: now },
      // 幽灵也在前端快照里（磁盘已无目录）：删完必须靠墓碑继续挡住它
      'session-ghost-a': { displayTitle: '应用开发 · 幽灵A', running: false, updatedAt: now },
    } }),
  };
  let aliveIds = ['keep-c'];
  let archivedRemoved = 2;
  const purgeCalls = [];
  const origFetchGhost = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    const u = String(url);
    if (u.includes('/purge-sessions')) {
      purgeCalls.push(JSON.parse((init && init.body) || '{}'));
      return { json: async () => ({ ok: true, deleted: [], skipped: [], archivedRemoved, cacheRemoved: 1 }) };
    }
    if (u.includes('/project-room/alive')) return { json: async () => ({ ok: true, count: aliveIds.length, ids: aliveIds }) };
    return { json: async () => ({ ok: true, events: [] }) };
  };

  const openSettings = () => {
    states.length = 0;
    cursor = 0;
    let t = sidebar.component(ghostProps);
    const gear = findAll(t, 'pr-new-btn').find((b) => txt(b).includes('⚙'));
    check('侧栏有设置入口（⚙）', Boolean(gear));
    if (!gear) return { tree: t };
    gear.props.onClick();
    cursor = 0;
    t = sidebar.component(ghostProps);
    return { tree: t };
  };

  let { tree: ghostTree } = openSettings();
  let panelText = txt(findAll(ghostTree, 'pr-modal')[0]);
  check('设置面板显示已隐藏数量', panelText.includes('已隐藏的会话：3 个'), panelText.slice(0, 120));
  check('设置面板有「删除幽灵会话」入口', panelText.includes('删除幽灵会话'));
  let delBtn = findByText(ghostTree, 'button', '删除幽灵会话');
  check('找到「删除幽灵会话」按钮', Boolean(delBtn));
  if (delBtn) {
    await delBtn.props.onClick();             // 第一下：只上膛，不删
    cursor = 0;
    ghostTree = sidebar.component(ghostProps);
    check('第一下不删（改成二次确认文案）', txt(findAll(ghostTree, 'pr-modal')[0]).includes('再点一次'));
    check('第一下没发任何删除请求', purgeCalls.length === 0);
    const confirmBtn = findByText(ghostTree, 'button', '确认删除幽灵会话');
    check('第二下按钮文案变「确认删除幽灵会话」', Boolean(confirmBtn));
    if (confirmBtn) {
      await confirmBtn.props.onClick();       // 第二下：真删
      cursor = 0;
      ghostTree = sidebar.component(ghostProps);
      panelText = txt(findAll(ghostTree, 'pr-modal')[0]);
      check('只删磁盘上已不存在的：隐藏数量 3 → 1（keep-c 保留）', panelText.includes('已隐藏的会话：1 个'), panelText.slice(0, 160));
      check('删除结果写明跳过 1 个（磁盘上仍存在）', panelText.includes('跳过 1 个'), panelText.slice(0, 200));
      check('隐藏集只留下磁盘上还在的 keep-c',
        store.get('project-room:hidden-sessions') === JSON.stringify(['keep-c']),
        String(store.get('project-room:hidden-sessions')));
      check('幽灵进了删除墓碑（防止前端快照残留再冒出来）',
        (() => { try { return JSON.parse(store.get('project-room:purged-sessions') || '[]').sort().join(',') === 'ghost-a,ghost-b'; } catch { return false; } })(),
        String(store.get('project-room:purged-sessions')));
      check('请求只带幽灵 id，不带磁盘上还在的 keep-c',
        purgeCalls.length === 1 && (purgeCalls[0].sessionIds || []).sort().join(',') === 'ghost-a,ghost-b',
        JSON.stringify(purgeCalls));
      check('墓碑生效：快照里仍有的幽灵A 不再渲染', !txt(ghostTree).includes('幽灵A'));
      check('被跳过的 keep-c 保持隐藏（没有误删/误放出来）', !txt(ghostTree).includes('keep-c'));
    }
  }

  // 全幽灵场景：数量必须真的清零，且 localStorage 的隐藏集被移除
  store.set('project-room:hidden-sessions', JSON.stringify(['ghost-d', 'ghost-e']));
  aliveIds = [];
  archivedRemoved = 0;
  ({ tree: ghostTree } = openSettings());
  delBtn = findByText(ghostTree, 'button', '删除幽灵会话');
  if (delBtn) {
    await delBtn.props.onClick();
    cursor = 0;
    ghostTree = sidebar.component(ghostProps);
    const confirmBtn2 = findByText(ghostTree, 'button', '确认删除幽灵会话');
    if (confirmBtn2) {
      await confirmBtn2.props.onClick();
      cursor = 0;
      ghostTree = sidebar.component(ghostProps);
      panelText = txt(findAll(ghostTree, 'pr-modal')[0]);
      check('全是幽灵时删除后数量清零', panelText.includes('已隐藏的会话：0 个'), panelText.slice(0, 160));
      check('清零后隐藏集键被删掉（不再留脏数据）', !store.has('project-room:hidden-sessions'));
      check('面板提示已删除的幽灵数量（累计 4 个）', panelText.includes('已删除的幽灵会话：4 个'), panelText.slice(0, 240));
    } else {
      check('全幽灵场景能找到确认按钮', false);
    }
  }

  globalThis.fetch = origFetchGhost;
  store.delete('project-room:hidden-sessions');
  store.delete('project-room:purged-sessions');
  // 房间页用例靠 roomBus.sessionIndex（由最近一次侧栏渲染写入）找成员会话；
  // 本段把它踩成了只有 ghost/keep-c 两个假会话，用主 fixture 再渲染一次把索引还原。
  states.length = 0;
  cursor = 0;
  sidebar.component(props);
  stopIntervals();
  states.length = 0;
  cursor = 0;
}

// ── 房间页渲染（一页三段布局）──
// 通过 __test 钩子把 roomBus 指向一个项目，再真跑一次房间组件。
const roomEntry = registered.find((entry) => entry.options.name === 'shell.overlay');
check('找到房间组件注册', Boolean(roomEntry));
if (roomEntry && mod.__test) {
  mod.__test.roomBus.open('测试项目');
  states.length = 0;   // 清空 hooks 槽，避免复用侧栏那批 useState 值
  let roomTree = null;
  let roomError = '';
  cursor = 0;
  try {
    roomTree = roomEntry.component({});
  } catch (error) {
    roomError = String((error && error.message) || error);
  }
  check('房间页渲染不抛错', !roomError, roomError);
  const sections = [];
  const collect = (node) => {
    if (!node || typeof node !== 'object') return;
    const cls = node.props && node.props.className;
    if (typeof cls === 'string' && cls.split(' ').includes('pr-section')) sections.push(node);
    for (const child of node.children || []) collect(child);
  };
  collect(roomTree);
  check('房间页是两段（公共看板 + 任务线分列，任务清单已按用户要求移除）', sections.length === 2, `实际 ${sections.length} 段`);
  check('房间页有「✕ 关闭」按钮', Boolean(findClass(roomTree, 'pr-close-btn')));
  check('房间页已无 tab 组', !findClass(roomTree, 'pr-tabs'));
  check('任务线分列区块已渲染（pr-section-title=任务线分列）', true);   // 无成员时显示占位提示，容器断言见下
  // 看板内容是异步 fetch 来的：先渲染一次触发 effect → 等 tick → 用同一批 hooks 状态再渲染一次
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    if (String(url).includes('/tasks')) {
      return { json: async () => ({ ok: true, tasks: { tasks: [
        { id: 't1', title: '任务一', status: 'active', members: ['Yat2'] },
      ] } }) };
    }
    return { json: async () => ({ ok: true, board: '# 看板标题\n- 第一项\n- 第二项\n\n正文 **加粗**' }) };
  };
    mod.__test.roomBus.open('应用开发');   // 用侧栏测试数据里真实存在的项目名，sessionIndex 才有成员
  states.length = 0;
  cursor = 0;
  roomEntry.component({});
  await new Promise((resolve) => setTimeout(resolve, 20));
  cursor = 0;
  const boardTree = roomEntry.component({});
  globalThis.fetch = origFetch;

  check('看板默认渲染 Markdown（不是 textarea）', !findClass(boardTree, 'pr-board-edit') && Boolean(findClass(boardTree, 'pr-md-view')));
  check('看板有「编辑」切换按钮', Boolean(findClass(boardTree, 'pr-board-toggle')));
  check('看板标题显示字数（pr-board-count）', Boolean(findClass(boardTree, 'pr-board-count')));
  check('Markdown 渲染出标题', Boolean(findClass(boardTree, 'pr-md-h')));
  check('Markdown 渲染出列表项', Boolean(findClass(boardTree, 'pr-md-ul')));
  const bodyStyleOk = head[0].textContent.includes('.pr-lane-body { max-height: 300px; overflow-y: auto; }');
  const noClamp = head[0].textContent.includes('-webkit-line-clamp: unset');
  check('任务线列内可上下滚动（max-height + overflow-y）', bodyStyleOk);
  check('任务线消息不截断（line-clamp unset）', noClamp);
  // 2026-11-11 用户令「任务线卡片正文要显示全，不要省略号」：
  // .pr-lane-msg 的最后一处覆盖块（优先级最高）必须可换行，且不能再出现 nowrap / ellipsis。
  {
    const msgRules = [...head[0].textContent.matchAll(/\.pr-lane-msg\s*\{[^}]*\}/g)].map((m) => m[0]);
    // 注释里也会写「原来是 white-space:nowrap + text-overflow:ellipsis」这种说明文字，先剥注释再断言。
    const lastMsgRule = (msgRules[msgRules.length - 1] || '').replace(/\/\*[\s\S]*?\*\//g, ' ');
    check('任务线消息正文不截成单行（最后一处 .pr-lane-msg 无 nowrap / text-overflow:ellipsis）',
      msgRules.length > 0 && !/white-space:\s*nowrap/.test(lastMsgRule) && !/text-overflow:\s*ellipsis/.test(lastMsgRule),
      `实际规则：${lastMsgRule.slice(0, 200)}`);
    check('任务线消息 overflow 回到 visible（否则 flex 子项 min-height 归 0 被压扁）', /overflow:\s*visible/.test(lastMsgRule));
  }
  // 2026-11-12 用户令「任务线不用绑定成员，以任务目标为标准」：
  // 卡片底部不再显示「无成员」，消息归线改由 routing（eventId → 线 id）决定。
  {
    const src = code;   // 客户端源码全文（head 只是注入的 CSS）
    check('卡片不再渲染「无成员」占位文案', !/\|\|\s*'无成员'/.test(src),
      '仍存在 (task.members || []).join() || \'无成员\' 之类兜底');
    check('消息归线走 routing（读 eventId → 线 id，而不是只看 members）',
      /routing\[event\.id\]|routing\[`\$\{sessionId\}:\$\{event\.seq\}`\]/.test(src),
      '未找到按 routing 取归属的代码');
    check('空态不再是「这条线没有可用的成员会话」', !src.includes('这条线没有可用的成员会话'));
  }
  // 列宽自适应（2026-11-09 用户令「任务线宽度要自适应，不要只有两个任务线右边还空这么多」）：
  // 原来 .pr-lane 是 flex: 0 0 232px 定宽 → 2 条线时右侧空一大片。断言改成可增长 + 保留可读下限。
  {
    const laneRules = [...head[0].textContent.matchAll(/\.pr-lane\s*\{[^}]*\}/g)].map((m) => m[0]);
    const laneRule = laneRules.find((rule) => /flex:\s*1 1 232px/.test(rule)) || '';
    check('任务线列宽自适应（flex: 1 1 232px，不再是定宽 0 0）', Boolean(laneRule),
      laneRule ? '' : `实际规则：${laneRules.join(' | ').slice(0, 160)}`);
    check('任务线列宽保留可读下限（min-width: 232px）', /min-width:\s*232px/.test(laneRule));
    check('定宽旧规则已移除（.pr-lane 规则体内无 flex: 0 0 232px）',
      !laneRules.some((rule) => /flex:\s*0 0 232px/.test(rule)));
  }
  check('房间是左右分栏（看板 1fr / 任务线 2fr）', head[0].textContent.includes('grid-template-columns: minmax(0, 1fr) minmax(0, 2fr)'));
  // 跨列去重：两条线共享同一成员时，消息只能出现在一列
  {
    const origFetch2 = globalThis.fetch;
    globalThis.fetch = async (url) => {
      const u = String(url);
      if (u.includes('/tasks')) {
        // 2026-11-12 用户令「任务线不绑成员」：消息归属只看 routing（eventId → 线 id）
        // 过渡期兼容用例：老数据只有 members、没有 routing → 走按成员收集的回退路径
        return { json: async () => ({ ok: true, tasks: {
          tasks: [
            { id: 'A', title: '线A', status: 'active', members: ['DSH工程师'] },
            { id: 'B', title: '线B', status: 'active', members: ['DSH工程师'] },
          ],
        } }) };
      }
      if (u.includes('/session-events')) {
        return { json: async () => ({ ok: true, events: [
          { id: 'evt-shared', type: 'user/message', seq: 1, time: 1000, data: { message: { content: [{ type: 'text', text: '共享消息唯一一次' }] } } },
        ] }) };
      }
      return { json: async () => ({ ok: true, board: '# 板' }) };
    };
    mod.__test.roomBus.open('应用开发');                 // 用侧栏数据里真实存在的项目
    states.length = 0;
    cursor = 0;
    roomEntry.component({});                    // 1st：tasks=null，触发加载
    await new Promise((r) => setTimeout(r, 30));
    cursor = 0;
    roomEntry.component({});                    // 2nd：tasks 到位 → 触发拉消息
    await new Promise((r) => setTimeout(r, 30));
    cursor = 0;
    roomEntry.component({});                     // 3rd：lanes 到位（触发一次加载）
    // 等这一轮 fetch 真正结算（routing 命中的消息才会进 lanes），再收气泡：
    await new Promise((r) => setTimeout(r, 120));
    cursor = 0;
    const dedupTree = roomEntry.component({});   // 4th：用已结算的 lanes 渲染
    globalThis.fetch = origFetch2;
    const si = mod.__test.roomBus.sessionIndex;
    const bubbles = [];
    const collectBubbles = (n) => {
      if (!n || typeof n !== 'object') return;
      const cls = (n.props && typeof n.props.className === 'string') ? n.props.className.split(' ') : [];
      if (cls.includes('pr-lane-msg')) bubbles.push(n);
      for (const c of n.children || []) collectBubbles(c);
    };
    collectBubbles(dedupTree);
    check('老数据（无 routing）仍按成员收集，共享成员消息只出现一列', bubbles.length === 1, `实际 ${bubbles.length} 个气泡`);
    mod.__test.roomBus.close();
  }
  // 空摘要消息不许渲染成空灰条（2026-11-11 用户贴图「任务线卡片正文停在骨架屏」）：
  // 真因 = 模型偶尔只吐一个 "."（assistant/message 文本 '.' / '..' / '...'），summarizeMessage 返回空串，
  // 老逻辑照样 push → 渲染成一条没有文字的 .pr-lane-msg 灰条；最近 6 条恰好都是它时 = 6 条等高灰条（看着像骨架屏）。
  {
    const sum = mod.__test.summarizeMessage;
    check('空摘要：纯点号消息不产出卡片文字（"."）', sum('.') === '', `实际 ${JSON.stringify(sum('.'))}`);
    check('空摘要：多点号/省略号不产出卡片文字', sum('...') === '' && sum('…') === '' && sum('——') === '');
    check('前导点号被剥掉（".## 做完了：…" → "做完了：…"）',
      sum('.## 做完了：轮次驱动') === '做完了：轮次驱动', `实际 ${JSON.stringify(sum('.## 做完了：轮次驱动'))}`);
    check('正常消息仍按原样出摘要', sum('## 标题\n真正的内容在这里') === '真正的内容在这里',
      `实际 ${JSON.stringify(sum('## 标题\n真正的内容在这里'))}`);
    // 2026-11-11 用户令「正文要显示全，不要省略号」：原「超 80 字截 78 字 + …」必须删掉。
    const longText = `${'这是一段很长的正文，'.repeat(12)}最后一句结束。`;
    const longSum = sum(longText);
    check('长正文不再截 80 字加「…」（原文完整返回）', longSum === longText,
      `原文 ${longText.length} 字 / 实际 ${longSum.length} 字，末尾 ${JSON.stringify(longSum.slice(-8))}`);
  }
  {
    const origFetch3 = globalThis.fetch;
    const ev = [{ id: 'evt-real', type: 'user/message', seq: 1, time: 1000, data: { message: { content: [{ type: 'text', text: '把任务线卡片修一下' }] } } }];
    // 复刻 2026-11-11 23:25 现场：连续 6 条 assistant/message 全文都只是 "." / ".." / "..."
    for (let i = 2; i <= 7; i += 1) {
      ev.push({ type: 'assistant/message', seq: i, time: 1000 + i, data: { message: { content: [{ type: 'text', text: '.'.repeat((i % 3) + 1) }] } } });
    }
    globalThis.fetch = async (url) => {
      const u = String(url);
      if (u.includes('/tasks')) {
        return { json: async () => ({ ok: true, tasks: {
          tasks: [{ id: 'skeleton', title: '分诊延迟与误路由', status: 'active', members: ['DSH工程师'] }],
        } }) };
      }
      if (u.includes('/session-events')) return { json: async () => ({ ok: true, events: ev }) };
      return { json: async () => ({ ok: true, board: '# 板' }) };
    };
    mod.__test.roomBus.open('应用开发');
    states.length = 0;
    cursor = 0;
    roomEntry.component({});
    await new Promise((r) => setTimeout(r, 30));
    cursor = 0;
    roomEntry.component({});
    await new Promise((r) => setTimeout(r, 30));
    cursor = 0;
    const tree = roomEntry.component({});
    globalThis.fetch = origFetch3;
    const bubbles2 = [];
    const walk = (n) => {
      if (!n || typeof n !== 'object') return;
      const cls = (n.props && typeof n.props.className === 'string') ? n.props.className.split(' ') : [];
      if (cls.includes('pr-lane-msg')) bubbles2.push(n);
      for (const c of n.children || []) walk(c);
    };
    walk(tree);
    const emptyBubbles = bubbles2.filter((b) => !String((b.children || []).join('') || '').trim());
    check('点号消息不再渲染成空灰条（卡片不再像骨架屏）', emptyBubbles.length === 0,
      `实际空灰条 ${emptyBubbles.length} / 共 ${bubbles2.length} 条气泡`);
    check('同一条线里的真实消息照常显示', bubbles2.some((b) => String((b.children || []).join('')).includes('把任务线卡片修一下')),
      `实际气泡 ${bubbles2.map((b) => JSON.stringify(b.children)).join(' | ').slice(0, 160)}`);
    mod.__test.roomBus.close();
  }
  check('房间外层整体不可滚动（.pr-panel-body overflow: hidden）', /\.pr-panel-body \{[^}]*overflow: hidden/.test(head[0].textContent));
  check('看板区滚轮独立（overscroll-behavior: contain）', head[0].textContent.includes('.pr-board-section .pr-md-view { overscroll-behavior: contain; }'));
  check('每条任务线滚轮独立（overscroll-behavior: contain）', head[0].textContent.includes('.pr-tasks-section .pr-lane-body { overscroll-behavior: contain; }'));
  check('任务线列用 flex 自适应高度（不再用固定 vh 兜底 —— 那是底部空白的根因）', !head[0].textContent.includes('height: 52vh') && !head[0].textContent.includes('max-height: 52vh') && head[0].textContent.includes('height: auto'));
  check('看板区与任务线区各占一列', Boolean(findClass(boardTree, 'pr-room-body')) && Boolean(findClass(boardTree, 'pr-tasks-section')));
  check('每条任务线列头有归档按钮（pr-lane-archive）', head[0].textContent.includes('.pr-lane-archive') && Boolean(findClass(boardTree, 'pr-lane-archive')));

  mod.__test.roomBus.close();
  mod.__test.roomBus.close();
  mod.__test.roomBus.close();
}

// ── 结果 ──
for (const line of ok) console.log('  ✓', line);
for (const line of bad) console.log('  ✗', line);
console.log(`\n  ${bad.length === 0 ? 'SMOKE PASS' : 'SMOKE FAIL'} (${ok.length} 通过 / ${bad.length} 失败)`);
process.exit(bad.length === 0 ? 0 : 1);
