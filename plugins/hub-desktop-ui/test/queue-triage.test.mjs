/**
 * queue 分诊纯函数测试（2026-11-08 用户令「queue 不要排队，改开分诊分身」）。
 * 只测不依赖 DSH 服务的判定逻辑——真正的投递/归档链路由宿主运行时验证。
 *
 * 跑法：node --test test/queue-triage.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  QUEUE_TRIAGE_TAG,
  isQueueTriageTitle,
  triageDecisionOf,
  triageDecisionFromEvents,
  triageSteeredTo,
} from '../index.js';

test('分诊分身标题识别', () => {
  assert.equal(isQueueTriageTitle(`应用开发 · DSH工程师｜${QUEUE_TRIAGE_TAG}-144501`), true);
  assert.equal(isQueueTriageTitle('应用开发 · DSH工程师｜切换提速'), false, '普通分身不算分诊');
  assert.equal(isQueueTriageTitle('应用开发 · Yat2'), false, '常驻本体不算分诊');
  assert.equal(isQueueTriageTitle(''), false);
  assert.equal(isQueueTriageTitle(undefined), false);
});

test('【分诊结论】解析 A/B/C', () => {
  assert.equal(triageDecisionOf('【分诊结论】A —— 纠偏，已 steer'), 'A');
  assert.equal(triageDecisionOf('【分诊结论】 B：这是独立任务'), 'B');
  assert.equal(triageDecisionOf('【 分诊结论 】C 判不准'), 'C');
  assert.equal(triageDecisionOf('分诊结论 D 非法'), '', '只有 A/B/C 算结论');
  assert.equal(triageDecisionOf('没有结论的普通文本'), '');
  assert.equal(triageDecisionOf(''), '');
  assert.equal(triageDecisionOf(null), '');
});

test('从会话事件里读结论（含 agent_message 的 tool/call args）', () => {
  const assistant = (text) => ({
    type: 'assistant/message',
    data: { message: { content: [{ type: 'text', text }] } },
  });
  const call = (name, args) => ({ type: 'tool/call', data: { name, args } });

  // 只在正文里
  assert.equal(triageDecisionFromEvents([assistant('【分诊结论】A —— 已 steer')]), 'A');
  // 只在 agent_message 的参数里（lab 实测踩过的形态：结论随工具调用发出去，正文看不到）
  assert.equal(
    triageDecisionFromEvents([call('agent_message', { target: '应用开发 · Yat2', text: '【分诊结论】B —— 独立任务' })]),
    'B',
  );
  // 正文给了 A、后来又用 agent_message 改判 C → 取最后一条
  assert.equal(
    triageDecisionFromEvents([
      assistant('【分诊结论】A —— 先判纠偏'),
      call('agent_message', { text: '【分诊结论】C —— 判不准，按 A 处理' }),
    ]),
    'C',
  );
  // 没有任何结论
  assert.equal(triageDecisionFromEvents([assistant('已读完主线，正在处理')]), '');
  assert.equal(triageDecisionFromEvents([]), '');
});

test('时间窗过滤：只认分诊开始之后的事件（防扫到上一次分诊的旧结论）', () => {
  const old = {
    type: 'tool/call', seq: 1, time: 1000,
    data: { name: 'agent_message', arguments: JSON.stringify({ text: '【分诊结论】B —— 上一轮的旧结论' }) },
  };
  const fresh = {
    type: 'tool/call', seq: 9, time: 5000,
    data: { name: 'agent_message', arguments: JSON.stringify({ text: '【分诊结论】A —— 本轮' }) },
  };
  assert.equal(triageDecisionFromEvents([old], 3000), '', '旧事件必须被时间窗过滤掉');
  assert.equal(triageDecisionFromEvents([old, fresh], 3000), 'A');
  assert.equal(triageDecisionFromEvents([old], 0), 'B', 'since=0 时不过滤');
});

test('「已 steer 进主线」判定（防兜底重复投递）', () => {
  const target = 'session-11111111-2222-3333-4444-555555555555';
  const steered = [{ type: 'tool/call', data: { name: 'taskline_prompt', args: { session: target, mode: 'steer', text: '补充' } } }];
  const steeredNested = [{ type: 'tool/call', data: { call: { name: 'taskline_prompt', args: { session: target, mode: 'steer' } } } }];
  const queued = [{ type: 'tool/call', data: { name: 'taskline_prompt', args: { session: target, mode: 'queue', text: '补充' } } }];
  const other = [{ type: 'tool/call', data: { name: 'taskline_prompt', args: { session: 'session-other', mode: 'steer' } } }];
  const otherTool = [{ type: 'tool/call', data: { name: 'taskline_messages', args: { session: target, mode: 'steer' } } }];
  const userMsg = [{ type: 'user/message', data: { message: { role: 'user', content: [{ type: 'text', text: 'steer' }] } } }];

  assert.equal(triageSteeredTo(steered, target), true);
  assert.equal(triageSteeredTo(steeredNested, target), true, '工具名在 call.name 里也要认');
  assert.equal(triageSteeredTo(queued, target), false, 'queue 不算已投递');
  assert.equal(triageSteeredTo(other, target), false, '别的会话不算');
  assert.equal(triageSteeredTo(otherTool, target), false, '不是投递工具就不算');
  assert.equal(triageSteeredTo(userMsg, target), false, '只看工具调用');
  assert.equal(triageSteeredTo([], target), false);
});
