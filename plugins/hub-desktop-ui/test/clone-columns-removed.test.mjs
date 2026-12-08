/**
 * 「取消分列视图」回归守卫（2026-11-09 用户令「本身和分身不要有分列视图了，分开单独显示对话就好」）
 *
 * 背景：CloneColumns 是「本体 + 各分身并排成多列」的会话主视图覆盖层。
 * 移除它有两种「假完成」的坑，本测试专门盯住：
 *
 *  ① **注册没真下掉**：只要 shell.overlay 那一行还活着，列就又出现了；
 *  ② **钩子残留 → 空白会话**（最阴的一个）：分列期间靠
 *     `html[data-hub-clone-cols] [data-conversation-content]{visibility:hidden}` 藏掉原生正文，
 *     而 CloneColumns 自己负责摘钩子。注册下掉后就没人摘了——只要还有任何一处
 *     `dataset.hubCloneCols = '1'`（例如 openSession 里「点击前预挂」那段），
 *     点开一个有分身的会话就会看到**整块会话正文消失**。
 *
 * 因此断言：
 *  1) 源码里不存在未注释的 `id: 'hub-clone-columns'` 注册；
 *  2) CSS 里不再有 `[data-hub-clone-cols] ... {visibility: hidden}` 这类藏正文规则；
 *  3) `dataset.hubCloneCols = '1'` 只允许出现在 CloneColumns 组件内部（2 处），
 *     openSession 里必须改成 delete（顺手清残留）；
 *  4) 分身子标签点击 = 打开它自己（openSession(clone.id)），不是打开父会话。
 *
 * 跑法：node --test test/clone-columns-removed.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.resolve(here, '..', 'lib', 'client.js'), 'utf8');

/** 去掉整行注释与块注释，只留可执行代码（用于「注册是否还活着」这类判断）。 */
function stripComments(text) {
  return text
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .split('\n')
    .map((line) => line.replace(/^\s*\/\/.*$/, ''))
    .join('\n');
}

const code = stripComments(src);

test('CloneColumns 不再注册到 shell.overlay（注册行已注释）', () => {
  assert.equal(code.includes("id: 'hub-clone-columns'"), false,
    '还残留未注释的 hub-clone-columns 注册 —— 分列视图会被重新挂载');
  // 组件本体允许保留（注释掉注册便于恢复），但注册必须死
  assert.ok(src.includes('function CloneColumns('), 'CloneColumns 组件本体应保留（可恢复）');
});

test('CSS 不再用 data-hub-clone-cols 藏掉原生会话正文', () => {
  const hideRule = /html\[data-hub-clone-cols\][^{]*\{[^}]*visibility:\s*hidden/;
  assert.equal(hideRule.test(code), false,
    'CSS 仍在 [data-hub-clone-cols] 下隐藏 [data-conversation-content] —— 钩子残留就会白屏');
  const composerHide = /html\[data-hub-clone-cols\][^{]*\[data-slot="conversation\.composer\.bar"\][^{]*\{[^}]*display:\s*none/;
  assert.equal(composerHide.test(code), false, 'CSS 仍会在钩子下藏掉原生输入框');
});

test('只有 CloneColumns 内部会挂钩子；openSession 只清钩子不挂钩子', () => {
  const setters = [...src.matchAll(/dataset\.hubCloneCols\s*=\s*'1'/g)].map((m) => m.index);
  assert.equal(setters.length, 2, `挂钩子的地方应只剩 CloneColumns 内 2 处，实际 ${setters.length} 处`);

  // 取 openSession 函数体（从定义到下一个顶层 const/函数声明前）
  const start = src.indexOf('const openSession = (id) => {');
  assert.ok(start > 0, '找不到 openSession');
  const end = src.indexOf('\n      };', start);
  const body = src.slice(start, end);
  assert.equal(/dataset\.hubCloneCols\s*=\s*'1'/.test(body), false,
    'openSession 还在预挂 data-hub-clone-cols —— 面板不挂载就没人摘钩子 → 会话正文空白');
  assert.match(body, /delete document\.documentElement\.dataset\.hubCloneCols/,
    'openSession 应顺手清掉可能残留的分列钩子');
});

test('分身子标签点击 = 打开它自己（不是打开父会话进分列）', () => {
  const start = src.indexOf('const cloneChips = [');
  assert.ok(start > 0, '找不到快捷栏分身子标签渲染块');
  // 切到「下一个同级 const 声明」为止，避免把后面的其它 openSession 算进来
  const next = src.indexOf('\n        const ', start);
  assert.ok(next > start, '找不到分身子标签块的结束位置');
  const body = src.slice(start, next);
  assert.match(body, /openSession\(clone\.id\)/, '分身子标签应 openSession(clone.id)');
  const calls = [...body.matchAll(/openSession\(([^)]*)\)/g)].map((m) => m[1].trim());
  assert.ok(calls.length > 0, '分身子标签块里没有 openSession 调用（点不动了？）');
  assert.deepEqual([...new Set(calls)], ['clone.id'],
    `分身子标签块里的 openSession 只允许 clone.id，实际 ${JSON.stringify(calls)}`);
});

test('分列取消后，侧栏 +N 徽标文案不再承诺「顶部并列显示」', () => {
  // 只查可执行代码：改动说明里会引用这句旧文案，注释不算
  assert.equal(code.includes('顶部并列显示'), false,
    '仍有「顶部并列显示」的悬停文案 —— 分列已取消，会误导用户');
});
