/**
 * 用户消息里的图片转发 / 分诊任务书回归测试（2026-11-09）。
 *
 * 用户报两条：
 *   ①「分诊的时候好像没有转述我发的图片」
 *   ②「怎么还有排队，不是说了不能排队，所有消息都立即分诊吗」
 *
 * ①的根因（实测事件结构见主文件注释）：
 *   - `handleHumanMessage` 只 filter `type === 'text'` 的块 → `{type:'image', attachment}`
 *     被整段丢掉；纯图片消息（无文字）还会在 `if (!text) return` 被整条跳过；
 *   - `summarizeInheritedContext` 读 `event.data.message`，而 **user/message 的 `data` 本身
 *     就是 message** → 继承上下文里一条用户轮次都没有（只剩本体自己的话）。
 * ②的根因在 `.hub/tmp/queue-triage.log`：`SKIP(active-triage)` 直接 return，消息留在原生队列。
 *
 * 跑法：node --test dsh/plugins/hub-desktop-ui/test/queue-image-forward.test.mjs
 */
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  attachmentsRootOf,
  attachmentPathOf,
  messagePartsOf,
  summarizeInheritedContext,
  buildQueueTriagePrompt,
} from '../index.js';

const SHA = '496e6be51ddc65dcb36e6a38f852ec908c4a0c17483b5e54185a87047ac32e0e';
const ROOT = 'C:\\Users\\tester\\.dsh\\attachments';

/** 与真实会话日志一致的用户消息 content（文字 + 原生图片附件）。 */
function realUserContent() {
  return [
    { type: 'text', text: '分诊的时候好像没有转述我发的图片' },
    {
      type: 'image',
      attachment: {
        attachmentId: `sha256:${SHA}`,
        mediaType: 'image/png',
        width: 315,
        height: 70,
        bytes: 4790,
        name: 'image.png',
      },
    },
  ];
}

test('messagePartsOf: 文字与图片两个通道都取到，图片路径按附件对象规则推导', () => {
  const parts = messagePartsOf(realUserContent(), { attachmentsRoot: ROOT });
  assert.equal(parts.text, '分诊的时候好像没有转述我发的图片');
  assert.equal(parts.images.length, 1);
  assert.equal(parts.images[0].attachmentId, `sha256:${SHA}`);
  assert.equal(parts.images[0].mediaType, 'image/png');
  assert.equal(parts.images[0].width, 315);
  assert.ok(parts.images[0].path.endsWith(`v1\\objects\\49\\${SHA}`), parts.images[0].path);
  assert.equal(parts.imageBlocks.length, 1, '原样块要能下发给分诊分身');
  assert.equal(parts.imageBlocks[0].type, 'image');
});

test('messagePartsOf: 纯图片消息不再被当成空消息（旧版在 text 过滤后就丢了）', () => {
  const parts = messagePartsOf([{ type: 'image', attachment: { attachmentId: `sha256:${SHA}` } }], { attachmentsRoot: ROOT });
  assert.equal(parts.text, '');
  assert.equal(parts.images.length, 1);
  assert.ok(parts.images[0].path);
});

test('messagePartsOf: 没有 attachmentsRoot 时不瞎猜路径（留空，由提示词兜底）', () => {
  const parts = messagePartsOf(realUserContent());
  assert.equal(parts.images.length, 1);
  assert.equal(parts.images[0].path, '');
});

test('attachmentPathOf: 非法 id / 空根目录一律返回空串', () => {
  assert.equal(attachmentPathOf('', ROOT), '');
  assert.equal(attachmentPathOf('not-a-sha', ROOT), '');
  assert.equal(attachmentPathOf(`sha256:${SHA}`, ''), '');
  assert.ok(attachmentPathOf(`sha256:${SHA}`, ROOT).includes(SHA));
});

test('attachmentsRootOf: DSH_ATTACHMENTS_DIR / DSH_HOME 可覆盖', () => {
  assert.equal(attachmentsRootOf({ DSH_ATTACHMENTS_DIR: 'D:\\a' }), 'D:\\a');
  assert.ok(attachmentsRootOf({ DSH_HOME: 'E:\\home' }).endsWith('attachments'));
});

test('summarizeInheritedContext: user/message 的 data 就是 message → 用户轮次必须出现', () => {
  const events = [
    { type: 'user/message', data: { role: 'user', content: realUserContent(), source: { kind: 'user' } } },
    { type: 'assistant/message', data: { message: { role: 'assistant', content: [{ type: 'text', text: '收到' }] } } },
  ];
  const summary = summarizeInheritedContext(events, { attachmentsRoot: ROOT });
  assert.match(summary, /【用户】分诊的时候好像没有转述我发的图片/);
  assert.match(summary, /另附 1 张图片/);
  assert.match(summary, new RegExp(SHA), '图片本地路径要写进继承上下文，分诊能 read_image');
  assert.match(summary, /【本体】收到/);
});

test('summarizeInheritedContext: 插件注入的 user 消息不算对话，纯图片用户轮次要保留', () => {
  const events = [
    { type: 'user/message', data: { role: 'user', content: [{ type: 'text', text: '【记忆自检】…' }], source: { kind: 'plugin:ai-agent-hub-reminders' } } },
    { type: 'user/message', data: { role: 'user', content: [{ type: 'image', attachment: { attachmentId: `sha256:${SHA}` } }], source: { kind: 'user' } } },
  ];
  const summary = summarizeInheritedContext(events, { attachmentsRoot: ROOT });
  assert.doesNotMatch(summary, /记忆自检/);
  assert.match(summary, /【用户】（无文字）（本条另附 1 张图片/);
});

test('buildQueueTriagePrompt: 带图时给出图片路径并要求先看图', () => {
  const prompt = buildQueueTriagePrompt({
    targetId: 'session-1',
    targetTitle: '应用开发 · DSH工程师',
    callerTitle: '应用开发 · DSH工程师',
    callerSessionId: 'session-1',
    originalText: '看这张图',
    inheritedContext: '',
    hasImage: true,
    images: [{ attachmentId: `sha256:${SHA}`, path: `${ROOT}\\v1\\objects\\49\\${SHA}`, mediaType: 'image/png', width: 315, height: 70 }],
  });
  assert.match(prompt, /这条消息附带的图片/);
  assert.match(prompt, /先看图，再判 A\/B\/C/);
  assert.match(prompt, new RegExp(SHA));
  assert.doesNotMatch(prompt, /没取到图片对象/);
});

test('buildQueueTriagePrompt: 有图但没取到附件对象时退化为「按 A 交主线」，不许猜', () => {
  const prompt = buildQueueTriagePrompt({
    targetId: 'session-1',
    targetTitle: '应用开发 · DSH工程师',
    originalText: '看这张图',
    inheritedContext: '',
    hasImage: true,
    images: [],
  });
  assert.match(prompt, /没取到图片对象/);
  assert.match(prompt, /一律按 A 交给主线/);
});

test('buildQueueTriagePrompt: 无图时不出现图片段落（不留无用噪声）', () => {
  const prompt = buildQueueTriagePrompt({
    targetId: 'session-1',
    targetTitle: '应用开发 · DSH工程师',
    originalText: '纯文字消息',
    inheritedContext: '',
    hasImage: false,
    images: [],
  });
  assert.doesNotMatch(prompt, /这条消息附带的图片/);
  assert.match(prompt, /纯文字消息/);
});
