/**
 * 任务线「编辑即置顶」排序测试（2026-11-12 用户令：
 * 「编辑的时候把当前编辑的任务线移到第一个」）。
 *
 * 被测函数 `orderLanesForDisplay` 不是模块导出，这里**直接从 lib/client.js 源码切片**再喂
 * 模拟 lanes 跑——测的是真代码，不是抄一份副本（副本会跟实现漂移），与
 * runbar-click.test.mjs / project-room/test/lane-order.test.mjs 同一套做法。
 *
 * 判据：
 * - 正在编辑 / 刚编辑过的那条线（pinnedKey）永远排第一，哪怕它活跃时间最旧；
 * - 没有钉线 → 活跃时间（activityOf）降序；
 * - 活跃时间相同 → 保持定义顺序（稳定，index 小者在前）；
 * - pinnedKey 不在列表里 → 退化成正常活跃排序，不抛错；
 * - 不就地改入参（slice 副本）。
 *
 * 跑法：node --test test/lane-edit-pin.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const clientPath = path.resolve(here, '..', 'lib', 'client.js');
const src = fs.readFileSync(clientPath, 'utf8').replace(/\r\n/g, '\n');

function sliceBetween(startMarker, endMarker) {
  const i = src.indexOf(startMarker);
  if (i < 0) throw new Error(`源码里找不到起点：${startMarker}`);
  const j = src.indexOf(endMarker, i + startMarker.length);
  if (j < 0) throw new Error(`源码里找不到终点：${endMarker}`);
  return src.slice(i, j + endMarker.length);
}

const orderLanesForDisplay = new Function(`
${sliceBetween('function orderLanesForDisplay(lanes, options = {}) {', '\n    }\n')}
return orderLanesForDisplay;
`)();

const lane = (key, at) => ({ key, title: key, at });
const activityOf = (entry) => entry.at;

test('编辑中的线排第一：即使它活跃时间最旧', () => {
  const lanes = [lane('fresh', 9000), lane('old', 1000), lane('editing', 500)];
  const ordered = orderLanesForDisplay(lanes, { pinnedKey: 'editing', activityOf });
  assert.deepEqual(ordered.map((e) => e.key), ['editing', 'fresh', 'old']);
});

test('没有钉线：按活跃时间降序', () => {
  const lanes = [lane('a', 5000), lane('b', 9000), lane('c', 1000)];
  assert.deepEqual(
    orderLanesForDisplay(lanes, { activityOf }).map((e) => e.key),
    ['b', 'a', 'c'],
  );
});

test('活跃时间相同：保持定义顺序（稳定）', () => {
  const lanes = [lane('third', 7000), lane('first', 7000), lane('second', 7000)];
  assert.deepEqual(
    orderLanesForDisplay(lanes, { activityOf }).map((e) => e.key),
    ['third', 'first', 'second'],
  );
});

test('钉线不在列表里（已归档/被过滤）：退化成正常排序，不抛错', () => {
  const lanes = [lane('a', 10), lane('b', 20)];
  assert.deepEqual(
    orderLanesForDisplay(lanes, { pinnedKey: 'gone', activityOf }).map((e) => e.key),
    ['b', 'a'],
  );
});

test('缺字段/坏数据不抛错：无 at、空列表、null 项', () => {
  const lanes = [{ key: 'x' }, { key: 'y', at: 5 }, null];
  const ordered = orderLanesForDisplay(lanes, { activityOf: (e) => (e && e.at) || 0 });
  assert.equal(ordered[0].key, 'y');
  // 没有 activityOf 时退化成定义顺序，不抛错
  assert.deepEqual(orderLanesForDisplay(lanes, {}).map((e) => (e ? e.key : null)), ['x', 'y', null]);
  assert.deepEqual(orderLanesForDisplay([]).length, 0);
  assert.deepEqual(orderLanesForDisplay(null).length, 0);
});

test('不就地修改入参顺序（slice 副本）', () => {
  const lanes = [lane('old', 1), lane('editing', 2)];
  const before = lanes.map((e) => e.key);
  orderLanesForDisplay(lanes, { pinnedKey: 'editing', activityOf });
  assert.deepEqual(lanes.map((e) => e.key), before);
});

test('接线检查：渲染侧用 orderLanesForDisplay + pinnedKey=editedLaneKey；⋯ 菜单写 editedLaneKey', () => {
  assert.match(src, /const activeLanes = orderLanesForDisplay\(/, '渲染侧必须调用 orderLanesForDisplay');
  assert.match(src, /pinnedKey:\s*editedLaneKey/, '排序必须接 editedLaneKey');
  assert.match(src, /const \[editedLaneKey, setEditedLaneKey\] = React\.useState\(''\)/,
    '必须有「正在编辑的线」状态');
  assert.match(src, /setEditedLaneKey\(String\(lane\.key\)\)/, '⋯ 菜单打开时必须记下正在编辑的线');
  // 只动显示顺序：归线读 routing 的既有逻辑不许被这次改动碰
  assert.match(src, /routingMap\[item\.eventId\] \|\| routingMap\[item\.key\]/, '归线仍只读 routing.json');
});
