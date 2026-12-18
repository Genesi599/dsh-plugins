/**
 * 任务线排序测试（2026-11-11 用户令：「任务线排序要按活跃时间排，把最近活跃的任务线排在最前面」）。
 *
 * 被测函数 `orderLanesByActivity` 不是模块导出，这里**直接从 ../client.js 源码切片**再喂
 * 模拟 lanes 跑——测的是真代码，不是抄一份副本（副本会跟实现漂移），与
 * hub-desktop-ui/test/runbar-click.test.mjs 同一套做法。
 *
 * 判据：
 * - 活跃时间（lastAt）大的排最前；
 * - 活跃时间相同 → 保持 tasks.json 定义顺序（index 小者在前，稳定排序）；
 * - 没有活跃时间（缺字段 / 0 / 非数字）→ 排最后，不报错；
 * - 排序不就地改入参（slice 副本），避免 tasks.json 数组被悄悄重排。
 *
 * 跑法：node --test test/lane-order.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const clientPath = path.resolve(here, '..', 'client.js');
// 源码是 CRLF：切片/正则前统一成 LF，锚点才好写（不影响被测逻辑）。
const src = fs.readFileSync(clientPath, 'utf8').replace(/\r\n/g, '\n');

function slice(startMarker, endMarker) {
  const i = src.indexOf(startMarker);
  if (i < 0) throw new Error(`源码里找不到起点：${startMarker}`);
  const j = src.indexOf(endMarker, i + startMarker.length);
  if (j < 0) throw new Error(`源码里找不到终点：${startMarker}`);
  return src.slice(i, j + endMarker.length);
}

const orderLanesByActivity = new Function(`
${slice('function orderLanesByActivity(entries) {', '\n    }\n')}
return orderLanesByActivity;
`)();

const lane = (id, index, lastAt) => ({ task: { id, title: id }, index, lastAt });

test('两条线活跃时间不同：最近活跃的排最前', () => {
  const entries = [lane('old', 0, 1000), lane('fresh', 1, 9000)];
  const ordered = orderLanesByActivity(entries);
  assert.deepEqual(ordered.map((e) => e.task.id), ['fresh', 'old']);
});

test('三条线乱序输入：严格按活跃时间降序', () => {
  const entries = [lane('a', 0, 5000), lane('b', 1, 9000), lane('c', 2, 1000)];
  assert.deepEqual(orderLanesByActivity(entries).map((e) => e.task.id), ['b', 'a', 'c']);
});

test('活跃时间相同：保持 tasks.json 定义顺序（index 小者在前）', () => {
  const entries = [lane('third', 2, 7000), lane('first', 0, 7000), lane('second', 1, 7000)];
  assert.deepEqual(orderLanesByActivity(entries).map((e) => e.task.id), ['first', 'second', 'third']);
});

test('没有活跃时间（0 / undefined / 非数字）的排最后，且不抛错', () => {
  const entries = [
    { task: { id: 'none' }, index: 0, lastAt: 0 },
    { task: { id: 'missing' }, index: 1 },
    { task: { id: 'nan' }, index: 2, lastAt: 'abc' },
    lane('fresh', 3, 4242),
  ];
  assert.deepEqual(orderLanesByActivity(entries).map((e) => e.task.id), ['fresh', 'none', 'missing', 'nan']);
});

test('不就地修改入参顺序（slice 副本）', () => {
  const entries = [lane('old', 0, 1), lane('fresh', 1, 2)];
  const before = entries.map((e) => e.task.id);
  orderLanesByActivity(entries);
  assert.deepEqual(entries.map((e) => e.task.id), before);
});

test('接线检查：加载侧写 lastAt、渲染侧用 orderLanesByActivity 排序后再截 8 列', () => {
  assert.match(src, /messages:\s*collected\.slice\(-6\),\s*lastAt/, '加载侧必须按线写 lastAt');
  assert.match(src, /orderLanesByActivity\(/, '渲染侧必须调用排序函数');
  // 加载侧不许再提前截断：否则第 9 条以后的线永远拿不到 lastAt、永远排不上来。
  assert.equal(
    /const activeTasks = \(tasks && Array\.isArray\(tasks\.tasks\) \? tasks\.tasks : \[\]\)\s*\n\s*\.filter\([^)]*\)\s*\n\s*\.slice\(0, 8\);/.test(src),
    false,
    '加载侧仍在 .slice(0, 8)，排序会失效',
  );
});
