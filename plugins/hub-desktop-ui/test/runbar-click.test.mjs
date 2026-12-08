/**
 * 快捷栏点击/开会话判定测试（2026-11-09 用户令：
 * 「快捷栏那里我没办法打开本体，点本体会打开分身，修复一下」）。
 *
 * 被测函数（splitCloneName / parentSessionIdOf / bodySessionOf / runbarGroups）不是模块导出，
 * 这里**直接从 lib/client.js 源码切片**再喂模拟 byId/archived 跑——保证测的是真代码，
 * 不是抄一份副本（副本会跟实现漂移）。
 *
 * 两眼判据：
 * - pill 主区域 = 打开本体（displayTitle 不带 ｜ 的那个会话）；取不到就 openTarget=null，**绝不落分身**；
 * - 分身子标签 = 打开它自己（openSession(clone.id)），各自的 id 不串。
 *
 * 跑法：node --test test/runbar-click.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const clientPath = path.resolve(here, '..', 'lib', 'client.js');
const src = fs.readFileSync(clientPath, 'utf8');

function slice(startMarker, endMarker) {
  const i = src.indexOf(startMarker);
  if (i < 0) throw new Error(`源码里找不到起点：${startMarker}`);
  const j = src.indexOf(endMarker, i);
  if (j < 0) throw new Error(`源码里找不到终点：${startMarker}`);
  return src.slice(i, j + endMarker.length);
}

const sliced = [
  slice('const TITLE_SENTENCE_CHARS =', ';\n'),
  slice('const TITLE_SENTENCE_PREFIXES =', '];\n'),
  slice('function splitSessionTitle(raw) {', '\n    }\n'),
  slice('const CLONE_SEP =', ';\n'),
  slice('function cloneSplitLabel(label) {', '\n    }\n'),
  slice('function parseCloneTitle(raw) {', '\n    }\n'),
  slice('const splitCloneName = (displayTitle) => {', '\n      };\n'),
  slice('const parentSessionIdOf = (project, base) => {', '\n      };\n'),
  slice('const bodySessionOf = (project, name) => {', '\n      };\n'),
  slice('const runbarGroups = (() => {', '\n      })();\n'),
];

const build = new Function('byId', 'archived', 'runningSessions', 'unreadSessions', `
${sliced.join('\n')}
return { splitCloneName, parentSessionIdOf, bodySessionOf, runbarGroups };
`);

const sess = (id, displayTitle, extra = {}) => ({
  id, displayTitle, blank: false, running: false, updatedAt: 0, ...extra,
});

function groups({ byId, archivedIds = [], runningIds = [] }) {
  const archived = new Set(archivedIds);
  const mod = build(byId, archived, runningIds.map((id) => byId[id]).filter(Boolean), []);
  return mod.runbarGroups;
}

const openedId = (group) => (group.openTarget ? String(group.openTarget.id) : 'null');

test('本体 + 2 分身：pill 主区域开本体，子标签各开自己', () => {
  const byId = {
    body: sess('body', '应用开发 · DSH工程师', { updatedAt: 100 }),
    c1: sess('c1', '应用开发 · DSH工程师｜弹窗排查', { running: true, updatedAt: 300 }),
    c2: sess('c2', '应用开发 · DSH工程师｜取消分列视图', { running: true, updatedAt: 200 }),
  };
  const list = groups({ byId, runningIds: ['c1', 'c2'] });
  assert.equal(list.length, 1, '本体 + 分身应聚合成一个 pill');
  const g = list[0];
  assert.equal(g.name, 'DSH工程师');
  assert.equal(openedId(g), 'body', 'pill 主区域必须落到本体（旧代码会落到最近活跃的分身）');
  assert.deepEqual(g.cloneMembers.map((c) => c.id).sort(), ['c1', 'c2'], '子标签 id 独立');
  assert.deepEqual(g.cloneMembers.map((c) => c.name).sort(), ['取消分列视图', '弹窗排查'], '子标签带任务名');
});

test('本体已归档：孤儿 pill 不可跳转，也不许跳分身', () => {
  const byId = {
    body: sess('body', '应用开发 · DSH工程师', { updatedAt: 100 }),
    c1: sess('c1', '应用开发 · DSH工程师｜弹窗排查', { running: true, updatedAt: 300 }),
  };
  const list = groups({ byId, archivedIds: ['body'], runningIds: ['c1'] });
  assert.ok(list.every((g) => openedId(g) === 'null'), '父会话归档后 parentId 解析为空，主区域只提示、不跳');
  assert.ok(list.some((g) => g.cloneMembers.some((m) => m.id === 'c1')), '落单分身仍能靠子标签打开');
});

test('本体不在 byId（会话冷）：主区域仍不落分身', () => {
  const byId = { c1: sess('c1', '应用开发 · DSH工程师｜弹窗排查', { running: true, updatedAt: 300 }) };
  const list = groups({ byId, runningIds: ['c1'] });
  assert.ok(list.every((g) => openedId(g) !== 'c1'), '最近活跃兜底已删除');
});

test('分身任务名超长/带括号：仍归父组，主区域仍是本体', () => {
  const byId = {
    body: sess('body', '应用开发 · DSH工程师', { updatedAt: 100 }),
    c1: sess('c1', '应用开发 · DSH工程师｜弹窗排查（第一轮，含取消分列）', { running: true, updatedAt: 300 }),
  };
  const list = groups({ byId, runningIds: ['c1'] });
  assert.equal(list.length, 1, 'splitSessionTitle 会把它判成句子 → 必须由 parseCloneTitle 兜住');
  assert.equal(openedId(list[0]), 'body');
});

test('无分身的普通 pill 照旧开自己', () => {
  const byId = { body: sess('body', '应用开发 · DSH工程师', { running: true, updatedAt: 100 }) };
  const list = groups({ byId, runningIds: ['body'] });
  assert.equal(openedId(list[0]), 'body');
  assert.equal(list[0].cloneMembers.length, 0);
});

test('跨项目同名不串（另一个项目的同名本体不会被认成父）', () => {
  const byId = {
    b1: sess('b1', '应用开发 · DSH工程师', { updatedAt: 100 }),
    b2: sess('b2', '其余项目 · DSH工程师', { updatedAt: 120 }),
    c1: sess('c1', '应用开发 · DSH工程师｜弹窗排查', { running: true, updatedAt: 300 }),
  };
  const g = groups({ byId, runningIds: ['c1'] })[0];
  assert.equal(g.project, '应用开发');
  assert.equal(openedId(g), 'b1');
});
