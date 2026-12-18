/**
 * taskline_prompt 投递判定回归测试（2026-11-09 用户令：一次快照 + 单一决策）。
 *
 * 背景（用户实测原始返回，同一次调用前后矛盾）：
 *   目标状态：🔴 运行中；本条已排队（本进程累计派发 1 条）——它会先跑完当前轮
 *   ...
 *   目标空闲，triage 退化为 queue（直接起一轮，不开分诊分身）；目标已写入 tasks.json
 * 根因：开头用 isRunningNow（事件集合 + agent.status）、末尾用 isSessionRunning
 * （Map + controller.list）各查一次，状态切换瞬间两份快照分歧。
 * 修法：planDelivery / deliveryConclusion / renderTasklinePrompt 三个纯函数共用**一次**快照，
 * 返回值与 render 只允许一个结论（已 steer / 已开分诊分身 / 已排队 / 已直接开始处理）。
 *
 * 跑法：node --test dsh/plugins/hub-desktop-ui/test/taskline-delivery.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import { decideRunning } from '../index.js';

// 2026-11-10 拆包：deliveryConclusion / renderTasklinePrompt / planDelivery 已搬进 dsh-hub-core
import { deliveryConclusion, renderTasklinePrompt, planDelivery } from 'dsh-hub-core';

function returned({ requestedMode, running, triageEnabled = true, targetIsTriage = false, triageOk = true } = {}) {
  const plan = planDelivery({ requestedMode, running, triageEnabled, targetIsTriage });
  const value = {
    ok: true,
    sessionId: 'session-1234567890abcdef1234567890abcdef',
    title: '应用开发 · DSH工程师',
    targetRunning: running,
    pendingDispatches: 1,
    mode: plan.mode,
    goal: '把活儿干完',
    goalWritten: true,
    goalCreated: true,
  };
  if (plan.note) value.note = plan.note;
  if (plan.mode === 'triage' && triageOk) {
    value.triageSessionId = 'session-triage-0001';
    value.triageTitle = '应用开发 · DSH工程师｜queue分诊-120000';
  }
  if (plan.mode === 'triage' && !triageOk) {
    // execute 里建分身失败会退回 queue 并写 note
    value.mode = 'queue';
    value.note = '分诊分身建不出来（mock），本条退回普通排队';
  }
  value.delivery = deliveryConclusion(value);
  return value;
}

/** render 里三种「投递结论」的关键词，必须互斥（同一返回只能命中一个）。 */
const OUTCOME_MARKERS = ['已开**分诊分身**', '已按 steer 投递', '已排队（', '已直接开始处理', '已中断其当前轮'];

function assertSingleConclusion(text) {
  const hits = OUTCOME_MARKERS.filter((marker) => text.includes(marker));
  assert.equal(hits.length, 1, `同一返回只能有一个结论，实际命中：${hits.join(' / ')}`);
}

test('运行中派活 → triage 开分诊分身（不排队、不判空闲）', () => {
  const value = returned({ requestedMode: 'triage', running: true });
  assert.equal(value.mode, 'triage');
  assert.equal(value.delivery, 'triage');
  const text = renderTasklinePrompt(value);
  assert.match(text, /目标状态：🔴 运行中/);
  assert.match(text, /已开\*\*分诊分身\*\*/);
  assert.doesNotMatch(text, /已排队/);
  assert.doesNotMatch(text, /目标空闲/);
  assertSingleConclusion(text);
});

test('运行中 + 显式 mode=queue → 真排队（唯一允许裸排队的路径之一）', () => {
  const value = returned({ requestedMode: 'queue', running: true });
  assert.equal(value.mode, 'queue');
  assert.equal(value.delivery, 'queued');
  const text = renderTasklinePrompt(value);
  assert.match(text, /已排队（本进程累计派发 1 条/);
  assert.doesNotMatch(text, /目标空闲/);
  assertSingleConclusion(text);
});

test('HUB_QUEUE_TRIAGE=0（triageEnabled=false）→ 全局回退 queue', () => {
  const value = returned({ requestedMode: undefined, running: true, triageEnabled: false });
  assert.equal(value.mode, 'queue');
  assert.equal(value.delivery, 'queued');
  assertSingleConclusion(renderTasklinePrompt(value));
});

test('运行中 + 显式 mode=steer → steer（不是排队）', () => {
  const value = returned({ requestedMode: 'steer', running: true });
  assert.equal(value.mode, 'steer');
  assert.equal(value.delivery, 'steer');
  const text = renderTasklinePrompt(value);
  assert.match(text, /已按 steer 投递/);
  assert.match(text, /\*\*不是排队\*\*/);
  assert.doesNotMatch(text, /已排队/);
  assertSingleConclusion(text);
});

test('空闲派活 → queue 变成「直接起一轮」，结论 started', () => {
  const value = returned({ requestedMode: 'triage', running: false });
  assert.equal(value.mode, 'queue');
  assert.equal(value.delivery, 'started');
  const text = renderTasklinePrompt(value);
  assert.match(text, /目标状态：🟢 空闲/);
  assert.match(text, /已直接开始处理/);
  assert.match(text, /直接起一轮/);
  assert.doesNotMatch(text, /已排队/);
  assertSingleConclusion(text);
});

test('空闲 + steer → 退化为 queue 并直接起一轮（不再说「排队等下一轮」）', () => {
  const plan = planDelivery({ requestedMode: 'steer', running: false });
  assert.equal(plan.mode, 'queue');
  assert.match(plan.note, /直接起一轮/);
  assert.doesNotMatch(plan.note, /排进队列/);
});

test('空闲 + interrupt → 无轮可中断，直接起一轮', () => {
  const plan = planDelivery({ requestedMode: 'interrupt', running: false });
  assert.equal(plan.mode, 'queue');
  assert.match(plan.note, /无需中断/);
});

test('跑着的分诊分身再被派活 → 防套娃改 steer（旧实现写的是 queue 却说 steer）', () => {
  const plan = planDelivery({ requestedMode: 'triage', running: true, targetIsTriage: true });
  assert.equal(plan.mode, 'steer');
  assert.match(plan.note, /不再开二级分诊/);
  assert.match(plan.note, /steer/);
});

test('分诊分身建不出来 → 退回排队，结论改 queued（note 说明原因，不自相矛盾）', () => {
  const value = returned({ requestedMode: 'triage', running: true, triageOk: false });
  assert.equal(value.mode, 'queue');
  assert.equal(value.delivery, 'queued');
  const text = renderTasklinePrompt(value);
  assert.match(text, /分诊分身建不出来/);
  assert.doesNotMatch(text, /目标空闲/);
  assertSingleConclusion(text);
});

test('单快照判定 decideRunning：正向证据优先（任一来源说 running 就算运行中）', () => {
  // 用户事故组合：agent.status 这一刻不是 running，但状态事件快照说 running →
  // 旧代码两处各判一次会分裂（开头空闲 / 末尾运行），现在只落 running=true 一个结论。
  assert.deepEqual(decideRunning({ agentStatus: 'idle', lastEvent: true }), { running: true, source: 'last-event' });
  assert.deepEqual(decideRunning({ agentStatus: undefined, lastEvent: true }), { running: true, source: 'last-event' });
  assert.deepEqual(decideRunning({ agentStatus: 'running', lastEvent: false }), { running: true, source: 'agent.status' });
  assert.deepEqual(decideRunning({ eventSeen: true }), { running: true, source: 'event' });
  // 全部明确空闲才算空闲
  assert.deepEqual(decideRunning({ agentStatus: 'idle', lastEvent: false }), { running: false, source: 'agent.status' });
  assert.deepEqual(decideRunning({ lastEvent: false }), { running: false, source: 'last-event' });
  // list 行只兜底，且没证据时默认空闲
  assert.deepEqual(decideRunning({ listRow: true }), { running: true, source: 'session-status' });
  assert.deepEqual(decideRunning({ listRow: false }), { running: false, source: 'session-status' });
  assert.deepEqual(decideRunning({}), { running: false, source: 'unknown' });
});

test('回归：用户 2026-11-09 的真实返回样例（运行中却「空闲退化」）修复后不可能再出现', () => {
  // 旧 bug 的返回体：targetRunning=true 却 mode=queue 且 note 说「目标空闲」——
  // 现在同一次快照 running=true 走 planDelivery 永远不会产出这个组合。
  const plan = planDelivery({ requestedMode: 'triage', running: true });
  assert.equal(plan.mode, 'triage', '运行中必须 triage，不许退化成裸 queue');
  assert.doesNotMatch(plan.note, /空闲/);
  const value = returned({ requestedMode: 'triage', running: true });
  const text = renderTasklinePrompt(value);
  assert.doesNotMatch(text, /目标空闲/, '运行中的返回不得出现「目标空闲」');
  assert.doesNotMatch(text, /本条已排队/, '运行中默认 triage 不得出现旧文案「本条已排队」');
  assert.match(text, /已开\*\*分诊分身\*\*/);
  // 真实分支一致性：状态行与结论行必须来自同一 running 值
  assert.match(text, /目标状态：🔴 运行中；已开\*\*分诊分身\*\*/);
});

test('失败返回只给失败原因（不掺投递结论）', () => {
  const text = renderTasklinePrompt({ ok: false, error: '找不到这个会话' });
  assert.match(text, /派活失败：找不到这个会话/);
  assert.equal(deliveryConclusion({ ok: false }), 'failed');
});

test('每种投递结论在 render 里都只命中一个关键词（三选一互斥）', () => {
  const cases = [
    returned({ requestedMode: 'triage', running: true }),
    returned({ requestedMode: 'steer', running: true }),
    returned({ requestedMode: 'queue', running: true }),
    returned({ requestedMode: 'triage', running: false }),
  ];
  for (const value of cases) {
    assertSingleConclusion(renderTasklinePrompt(value));
  }
});
