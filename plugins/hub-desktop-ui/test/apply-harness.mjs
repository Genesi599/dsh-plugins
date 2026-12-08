// 离线 apply() 验收器 v3：真跑 apply() + **逐个调用每个工具的 execute()**，把
// 「引用到作用域外的符号」这类只有运行时才炸的错误抓出来，不用重启 Host。
//
// 2026-11-10 三次教训：
//   f4cafd7  崩在 INTERRUPT_IDLE_WAIT_MS（注册阶段）
//   67cb431  崩在 liveRunning（execute 阶段）
//   两者 node --check 都查不出来，也不被「模拟 register」发现——只有真跑 execute 才暴露。
//
// 判定规则：
//   · `ReferenceError: X is not defined`  → **REAL DEFECT**（符号搬走了没接上）
//   · 其它异常（X is not a function / undefined 属性）= mock 环境产物，忽略
//
// 副作用防护：config.syncBridge=false 关掉 HTTP 桥；setTimeout 全部跳过；进程强制退出。
//
// 用法：node .hub/tmp/apply-harness.mjs [插件目录名]
import { pathToFileURL } from 'node:url';
import { readFileSync, statSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

// 相对脚本自身位置解析（这样从插件目录或仓库根跑都可以）
const here = dirname(fileURLToPath(import.meta.url));
const pluginRoot = resolve(here, '..');
const entry = resolve(pluginRoot, 'index.js');
const dir = pluginRoot.split(/[\\\\/]/).pop();

const calls = { get: [], on: [], effect: [], tools: [], routes: [], handlers: new Map() };
const noop = () => {};
const disposer = () => ({ dispose: noop });

const makeStub = (name) =>
  new Proxy(function stub() {}, {
    get(_t, prop) {
      if (prop === 'then') return undefined;
      if (prop === Symbol.toStringTag) return String(name);
      if (prop === 'archivedSessionIds') return [];
      if (prop === 'status') return 'idle';
      if (prop === 'id') return `mock-${String(name)}`;
      return makeStub(`${String(name)}.${String(prop)}`);
    },
    apply() { return makeStub(`${String(name)}()`); },
    has() { return true; },
  });

// service：常用方法给 no-op 实现（让代码走完流程但不产生真实效果），其余走 Proxy
const serviceStub = (name) => {
  // tools 服务必须被捕获，否则看不到工具注册（apply 里用的是 hub.tools，不是 ctx.tools）
  if (name === 'tools') {
    return {
      register(def) {
        if (!def || !def.name) throw new Error('tools.register 收到无 name 的定义');
        calls.tools.push(def);
        return disposer();
      },
    };
  }
  const base = {
    id: `mock-${name}`,
    status: 'idle',
    archivedSessionIds: [],
    list: async () => [],
    get: () => undefined,
    has: () => false,
    inspect: async () => ({ entries: [] }),
    observeSession: async () => ({ events: [], header: { displayTitle: '测试 · mock' } }),
    rename: async () => {},
    prompt: async () => {},
    register: () => disposer(),
    unarchiveSession: async () => {},
    resolveAgent: async () => ({ agent: { session: { id: 'mock' } } }),
  };
  return new Proxy(base, {
    get(target, prop) {
      if (prop in target) return target[prop];
      if (prop === 'then') return undefined;
      return makeStub(`${name}.${String(prop)}`);
    },
  });
};

const ctx = {
  get(name) { calls.get.push(String(name)); return serviceStub(String(name)); },
  on(event, handler) {
    const name = String(event ?? '');
    calls.on.push(name);
    // 记下回调，供后面的 fire() 触发（欠账 #1：分诊全挂在事件上，不触发就测不到）
    if (typeof handler === 'function') {
      if (!calls.handlers.has(name)) calls.handlers.set(name, []);
      calls.handlers.get(name).push(handler);
    }
    return noop;
  },
  effect(fn) {
    calls.effect.push('effect');
    try {
      const r = typeof fn === 'function' ? fn() : fn;
      return typeof r === 'function' ? r : noop;
    } catch (error) {
      throw new Error(`ctx.effect 回调抛错：${error && error.stack ? error.stack.split('\n').slice(0, 5).join(' | ') : error}`);
    }
  },
  // 关键：12 个工具注册在 ctx.inject(['tools'], (hub) => {...}) 里（不是 effect），
  // 必须立刻执行回调，否则 harness 看不到任何工具，等于白测。
  inject(services, fn) {
    calls.inject = calls.inject || [];
    calls.inject.push(Array.isArray(services) ? services.join(',') : String(services));
    if (typeof fn === 'function') {
      try { fn(ctx); } catch (error) {
        throw new Error(`ctx.inject 回调抛错：${error && error.stack ? error.stack.split('\n').slice(0, 5).join(' | ') : error}`);
      }
    }
    return noop;
  },
  tools: {
    register(def) {
      if (!def || !def.name) throw new Error('tools.register 收到无 name 的定义');
      calls.tools.push(def);
      return disposer();
    },
  },
  webServer: {
    register(route) {
      if (!route || !route.path) throw new Error('webServer.register 收到无 path 的路由');
      calls.routes.push(String(route.path));
      return disposer();
    },
    get: () => undefined,
    effect: (fn) => { try { fn(); } catch { /* ignore */ } return noop; },
  },
};
ctx.server = ctx.webServer;

// 定时器全部跳过（插件用它们做看门狗/扫描/轮询）
const realSetTimeout = global.setTimeout;
const realSetInterval = global.setInterval;
global.setTimeout = (fn, ms, ...rest) => (ms ? { unref: noop, ref: noop } : realSetTimeout(fn, 0, ...rest));
global.setInterval = () => ({ unref: noop, ref: noop });

process.env.DSH_HUB_ROOT ||= process.cwd();

const REAL_DEFECT = /^(?:ReferenceError: )?(.+) is not defined$/;

// 给每个工具造一份「什么都不做但类型对」的参数
// 2026-11-10：`mock-value` 这种占位标题会被工具内的「标题格式」校验早退掉，
// 从而走不到真正会崩的代码路径（taskline_create 的 `args.preset || defaultPreset`
// 就是这样漏掉的）。所以给几个关键工具备一份**能穿过前置校验**的合法参数。
const REALISTIC_ARGS = {
  // 合法的「<项目> · <成员>」标题，且**故意不传 preset** —— 专门打 `|| defaultPreset` 这条分支
  taskline_create: { title: '应用开发 · 测试工程师' },
};

function mockArgsFor(def) {
  const props = def?.parameters?.properties || {};
  const args = {};
  for (const [key, spec] of Object.entries(props)) {
    const type = spec && spec.type;
    if (type === 'boolean') args[key] = false;
    else if (type === 'number' || type === 'integer') args[key] = 0;
    else if (type === 'array') args[key] = [];
    else if (type === 'object') args[key] = {};
    else args[key] = '';
  }
  // 必填的字符串给点真实感，避免一律空串走「参数校验失败」早退
  const required = new Set(def?.parameters?.required || []);
  for (const key of required) if (typeof args[key] === 'string' && !args[key]) args[key] = 'mock-value';
  // 有实测参数样例的，整份覆盖（保留未提及的键）
  if (REALISTIC_ARGS[def?.name]) Object.assign(args, REALISTIC_ARGS[def.name]);
  return args;
}

try {
  const mod = await import(pathToFileURL(entry).href);
  const apply = mod.apply || mod.default?.apply;
  if (typeof apply !== 'function') throw new Error('模块没有导出 apply()');
  console.log(`  加载 ${dir}/index.js  ✓  (name=${mod.name || '-'})`);
  // syncBridge:false 关掉真实 HTTP 监听（否则会占 8900/8901 并让进程不退出）
  const dispose = await apply(ctx, { syncBridge: false });
  console.log('  apply(ctx) 跑通 ✓');
  console.log(`    注册工具 ${calls.tools.length} 个 / 路由 ${calls.routes.length} 条 / 订阅 ${calls.on.length} 个 / effect ${calls.effect.length} 次`);

  // ── 关键：逐个真调 execute()，抓 ReferenceError
  const defects = [];
  const benign = [];
  for (const def of calls.tools) {
    const exec = def.execute || def.handler;
    if (typeof exec !== 'function') { defects.push(`${def.name}: 没有 execute`); continue; }
    try {
      const out = await exec(mockArgsFor(def), { signal: new AbortController().signal, hub: ctx, ctx });
      void out;
    } catch (error) {
      const msg = String((error && error.message) || error);
      const m = (error instanceof ReferenceError) ? (REAL_DEFECT.exec(msg) || [null, msg]) : REAL_DEFECT.exec(msg);
      if (m) defects.push(`${def.name}: ReferenceError: ${m[1]} is not defined`);
      else benign.push(`${def.name}: ${msg.slice(0, 70)}`);
    }
  }
  if (defects.length) {
    console.log(`\n  ❌ 真实缺陷 ${defects.length} 个（作用域外的符号）：`);
    defects.forEach((d) => console.log(`    · ${d}`));
    process.exitCode = 1;
  } else {
    console.log(`\n  ✓ 全部 ${calls.tools.length} 个工具 execute() 未出现 ReferenceError`);
  }
  if (benign.length) {
    console.log(`  （mock 环境噪音 ${benign.length} 条，非缺陷）`);
    benign.slice(0, 6).forEach((b) => console.log(`    · ${b}`));
  }

  // ── 关键（欠账 #1）：逐个触发 ctx.on 的回调，抓「事件路径」里的 ReferenceError
  // 分诊（spawnQueueTriage / handleHumanMessage / pullFromQueueAndTriage …）全挂在事件上，
  // 只调工具 execute 完全覆盖不到；2026-11-10 之前两次搬迁失败都栽在这种「只有真跑才炸」的地方。
  const EVENT_FIXTURES = [
    ['api-session/status', ['mock-session-id', true], '（会话运行态）'],
    ['agent/inbox/inserted', [{ agent: { id: 'mock-session-id' }, message: { id: 'mock-msg-1', source: { kind: 'user', rpcId: 'diagnostic-1' }, content: [{ type: 'text', text: '诊断用消息' }] } }], '（真人消息进 inbox）'],
    ['session/event', [{ session: { id: 'mock-session-id' }, data: { id: 'mock-msg-2', source: { kind: 'user', rpcId: 'diagnostic-2' }, content: [{ type: 'text', text: '诊断用消息 2' }] } }], '（会话事件）'],
    ['agent/turn-stopping', [{ agent: { id: 'mock-session-id', session: { id: 'mock-session-id' } } }], '（轮次收尾）'],
    ['tools/pre-execute', [{ name: 'taskline_list', args: {} }], '（工具前置）'],
    ['agent/error', [{ agent: { id: 'mock-session-id' }, error: new Error('mock') }], '（agent 报错）'],
    ['agent/created', [{ agent: { id: 'mock-session-id', session: { id: 'mock-session-id' } } }], '（agent 创建）'],
    ['agent/disposed', [{ agent: { id: 'mock-session-id', session: { id: 'mock-session-id' } } }], '（agent 销毁）'],
  ];
  // 关键：分诊的异常被外层 try/catch 吞进 triageLog（.hub/tmp/queue-triage.log），
  // 所以光看 fire() 有没有抛是不够的 —— 还要读日志增量里的 ReferenceError。
  const TRIAGE_LOG = resolve(pluginRoot, '..', '..', '..', '.hub', 'tmp', 'queue-triage.log');
  const logSizeOf = () => { try { return statSync(TRIAGE_LOG).size; } catch { return 0; } };
  const readLogSince = (from) => {
    try {
      const buf = readFileSync(TRIAGE_LOG);
      return buf.subarray(Math.min(from, buf.length)).toString('utf8');
    } catch { return ''; }
  };
  const logBefore = logSizeOf();
  const eventDefects = [];
  let firedTotal = 0;
  for (const [event, args, label] of EVENT_FIXTURES) {
    const list = calls.handlers.get(event) || [];
    for (const handler of list) {
      firedTotal += 1;
      try {
        await handler(...args);
      } catch (error) {
        const msg = String((error && error.message) || error);
        if (error instanceof ReferenceError) eventDefects.push(`${event}${label}: ReferenceError: ${msg}`);
        // 其它异常 = mock 环境噪音
      }
      // 给 async handler 里的 await 一点时间落地
      await new Promise((r) => realSetTimeout(r, 5));
    }
  }
  // 被外层 catch 吞掉的异常只能从日志里看
  const logDelta = readLogSince(logBefore);
  const swallowed = logDelta.split(/\r?\n/).filter((line) => /ReferenceError|is not defined/.test(line));
  if (swallowed.length) {
    for (const line of swallowed.slice(0, 8)) eventDefects.push('[日志] ' + line.slice(0, 180));
  }
  console.log(`\n  ✓ 触发事件回调 ${firedTotal} 次（覆盖 ${[...calls.handlers.keys()].filter((k) => EVENT_FIXTURES.some(([n]) => n === k)).length} 类事件）`);
  if (eventDefects.length) {
    console.log(`  ❌ 事件路径真实缺陷 ${eventDefects.length} 个：`);
    eventDefects.forEach((d) => console.log(`    · ${d}`));
    process.exitCode = 1;
  } else {
    console.log('  ✓ 事件回调路径未出现 ReferenceError');
  }
  if (typeof dispose === 'function') {
    try { dispose(); console.log('  dispose ✓'); } catch (e) { console.log('  dispose 抛错：', String(e.message).slice(0, 100)); }
  }
console.log((defects.length || eventDefects.length) ? '\n  ❌ HARNESS FAIL' : '\n  ✅ HARNESS PASS');
} catch (error) {
  console.log('\n  ❌ HARNESS FAIL（apply 阶段）');
  console.log('  ' + String(error && (error.stack || error.message || error)).split('\n').slice(0, 8).join('\n  '));
  process.exitCode = 1;
} finally {
  global.setTimeout = realSetTimeout;
  global.setInterval = realSetInterval;
  realSetTimeout(() => process.exit(process.exitCode || 0), 80).unref?.();
}
