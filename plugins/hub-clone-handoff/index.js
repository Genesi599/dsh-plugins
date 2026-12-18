/**
 * dsh-clone-handoff — 分身归档时的交接档案。
 *
 * 2026-11-10 从 hub-desktop-ui/index.js（原 L1293-1378）整块搬出：
 *   collectEvents(hub, session, sessionId)        取会话事件（live session → sessionController.inspect）
 *   writeCloneHandoff(project, memberName, …)     机械抽取全部 assistant 输出落盘
 *
 * 为什么需要：DSH 没有删除会话的 API，分身只能归档；归档后信息埋在历史会话里没人看。
 * 交接档案把成果落成普通 Markdown，grep 就能找。
 *
 * 一个实测坑：session-51e9dedd 21:12:16 归档读到 0 条，而它的 jsonl.zstd 21:12:18 才落盘
 * （263 KB，内容齐全）——归档早于持久化 2 秒。调用方（hub-desktop-ui）已加「0 条就等 1.2s 重读」
 * 的兜底；本模块只负责抽取与落盘。
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

export const PACKAGE_VERSION = '0.1.0';

/**
 * 取会话事件：优先 live session，其次 sessionController.inspect。
 *
 * 2026-11-11 修（用户报「分身停在半路」误报 + 交接档案全空）：
 *   ① **补 `snapshotEvents()` 兜底** —— `hub-core/session-events.js:286` 有这一步，本包漏了。
 *      刚结束的会话 `attached.events` 常常不是数组（或只有很短的窗口），
 *      只有 `snapshotEvents()` 才拿得到完整事件；拿不到就等于「0 条 assistant」。
 *   ② **空结果重试** —— 文件头记过「归档早于持久化约 2s」（session-51e9dedd 实测）。
 *      以前只有 hub-desktop-ui 的手动归档路径有 1.2s 重读兜底，
 *      而 `agent/turn-stopping` 的分身收尾守卫（hub-desktop-ui:1960）与
 *      分诊收尾（hub-queue-triage finalizeQueueTriage）都是**一次读过就算**，
 *      于是：`cloneHandoffEvidence([])` 恒为 false → 每个已交接的分身都被判成「停在半路」，
 *      交接档案也永远是「assistant 消息数：0」的空壳（实测 5 份档案全是 588–612 B 模板）。
 *   ③ 调用方没传 session 时自己从 `sessions.get(id)` 取，别要求调用方先取好。
 *
 * 代价：只有**首次读到空**时才等待（300/800/1500ms，最坏 ~2.6s）；有事件就零延迟返回。
 */
const EMPTY_RETRY_DELAYS = [300, 700, 1000];

export async function collectEvents(hub, session, sessionId) {
  const id = String(sessionId || (session && session.id) || '').trim();
  const asEvents = (value) => {
    if (Array.isArray(value)) return value;
    if (value && Array.isArray(value.entries)) return value.entries;
    return null;
  };

  const readOnce = async () => {
    // ① live session：调用方传的，或自己从 store 取
    let attached = session;
    if (!attached && id) {
      try {
        const store = hub.get('sessions');
        attached = store && typeof store.get === 'function' ? store.get(id) : undefined;
      } catch { /* 拿不到活会话就当冷的处理 */ }
    }
    if (attached) {
      const hit = asEvents(attached.events);
      if (hit && hit.length) return hit;
      if (typeof attached.snapshotEvents === 'function') {
        try {
          const snap = asEvents(attached.snapshotEvents());
          if (snap && snap.length) return snap;
        } catch { /* ignore */ }
      }
    }
    // ② 冷会话：sessionController.inspect（只读，不激活 agent）
    if (id) {
      try {
        const controller = hub.get('sessionController');
        if (controller && typeof controller.inspect === 'function') {
          const info = await controller.inspect(id);
          for (const candidate of [
            info && info.events,
            info && info.entries,
            info && info.prefix,
            info && info.record && info.record.events,
          ]) {
            const hit = asEvents(candidate);
            if (hit && hit.length) return hit;
          }
        }
      } catch { /* 会话不存在 / 读不到 → 空池 */ }
    }
    return null;
  };

  let events = await readOnce();
  if (events) return events;
  for (const delay of EMPTY_RETRY_DELAYS) {
    await new Promise((resolve) => setTimeout(resolve, delay));
    events = await readOnce();
    if (events) return events;
  }
  return [];
}

/**
 * 分身归档交接档案（2026-10-23 用户要求「分身回收要有交接摘要」）：
 * 归档带「｜」的分身成功后，机械抽取它**全部 assistant 输出**（不调 LLM），
 * 写到 `.hub/projects/<项目>/clone-handoffs/<分身名>-<YYYYMMDD-HHmm>.md`，
 * 供管理者/父 agent 事后 grep，避免信息埋在归档会话里没人看。
 * @returns {{ok:boolean, path?:string, assistantMessages?:number, error?:string}}
 */
export function writeCloneHandoff(project, memberName, sessionId, title, events, root = process.cwd()) {
  try {
    const safeProject = String(project || '').replace(/[\\/:*?"<>|]/g, '_').trim();
    const safeName = String(memberName || 'clone').replace(/[\\/:*?"<>|]/g, '_').trim() || 'clone';
    if (!safeProject) return { ok: false, error: 'invalid project' };
    const dir = join(root, '.hub', 'projects', safeProject, 'clone-handoffs');
    mkdirSync(dir, { recursive: true });
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`;
    const file = join(dir, `${safeName}-${stamp}.md`);

    const assistantTexts = [];
    for (const event of Array.isArray(events) ? events : []) {
      if (!event || event.type !== 'assistant/message') continue;
      const message = (event.data || {}).message || {};
      const parts = Array.isArray(message.content) ? message.content : [];
      const text = parts
        .filter((part) => part && part.type === 'text' && typeof part.text === 'string')
        .map((part) => part.text)
        .join('')
        .trim();
      if (!text) continue;
      const at = Number(event.time) || 0;
      const timeLabel = at ? new Date(at).toLocaleString('zh-CN', { hour12: false }) : '';
      assistantTexts.push({ timeLabel, seq: event.seq, text });
    }

    const lines = [];
    lines.push(`# 分身交接档案：${memberName}`);
    lines.push('');
    lines.push(`- 会话标题：${title || '（未命名）'}`);
    lines.push(`- sessionId：${sessionId}`);
    lines.push(`- 归档时间：${now.toLocaleString('zh-CN', { hour12: false })}`);
    lines.push(`- assistant 消息数：${assistantTexts.length}`);
    lines.push('');
    lines.push('> 机械抽取（未调 LLM）：下面是该分身全部的 assistant 输出，逐条截断至约 2000 字符。');
    lines.push(`> 完整原文在归档会话 \`${sessionId}\`，需要时 \`taskline_archive restore\` 恢复查看。`);
    lines.push('');
    if (assistantTexts.length === 0) {
      lines.push('（该分身没有任何 assistant 文本输出——只有工具调用或为空回合。）');
    }
    assistantTexts.forEach((item, index) => {
      const clipped = item.text.length > 2000 ? `${item.text.slice(0, 2000)}\n…（已截断，共 ${item.text.length} 字符）` : item.text;
      lines.push(`## ${index + 1}.${item.timeLabel ? ` ${item.timeLabel}` : ''}${item.seq !== undefined ? `（seq ${item.seq}）` : ''}`);
      lines.push('');
      lines.push(clipped);
      lines.push('');
    });
    writeFileSync(file, `${lines.join('\n')}\n`, 'utf8');
    return { ok: true, path: file, assistantMessages: assistantTexts.length };
  } catch (error) {
    return { ok: false, error: String((error && error.message) || error) };
  }
}
