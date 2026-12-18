/**
 * 会话事件池 + 「渲染用精简事件」（Host 半）。
 *
 * 为什么放在 Host 侧：分身分列要求「每一列都显示该会话的完整对话」，但客户端
 * 只能通过 `sessions.retain(id)` → `binding.eventSource.getSnapshot()` 拿事件，
 * 而那条路只有**本 Client 已经打开过**的会话才有窗口快照；冷会话（分列里绝大多数
 * 列）拿不到任何事件，旧实现于是每列只剩一行「点 ↗ 打开」占位。
 *
 * 这里给客户端一条只读的持久事件通道：
 * - 活会话：直接取 Host 内存事件（含本轮正在跑的）；
 * - 冷会话：`sessionController.inspect(id)` 只读持久层，**不激活 agent**。
 *
 * 另外持久日志里的 `assistant/message` 是压缩形态——正文不在 `data.message` 里，
 * 而在 `assistant/chunk` 的 `block-end` / `text-chunks` / `reasoning-chunks` 里
 * （同 `lib/sync-bridge.js` 的 scanConversation，2026-10-20 对真实日志逐条核对过）。
 * 客户端只读 `data.message` 会把 agent 回复整段丢掉，所以这里按 turn:step 重建
 * 文本，只回传渲染真正需要的字段。
 */

/** 一条 message 的 content → {text, reasoning}（真实日志里 reasoning 是 content 里的
 * `{type:'reasoning', text}` 块，2026-10-21 解压 `session.v4.jsonl.zstd` 核对过）。 */
function messageParts(message) {
  const parts = Array.isArray(message && message.content) ? message.content : [];
  let text = '';
  let reasoning = '';
  for (const part of parts) {
    if (!part || typeof part.text !== 'string') continue;
    if (part.type === 'text') text += part.text;
    else if (part.type === 'reasoning') reasoning += part.text;
  }
  return { text: text.trim(), reasoning: reasoning.trim() };
}

/** 数据流里的 `block-end` 文本（兼容数组 / `{chunks}` / `{events}` 三种包法）。 */
function streamText(stream) {
  if (!stream) return '';
  const chunks = Array.isArray(stream)
    ? stream
    : Array.isArray(stream.chunks)
      ? stream.chunks
      : Array.isArray(stream.events)
        ? stream.events
        : [];
  const texts = [];
  for (const chunk of chunks) {
    const block = chunk && chunk.block;
    if (block && block.type === 'text' && typeof block.text === 'string') texts.push(block.text);
  }
  return texts.join('').trim();
}

/** 工具名：`data.name` 为主，兼容常见别名（与客户端 toolNameOf 同口径）。 */
function toolNameOf(event) {
  const data = (event && event.data) || {};
  const call = data.call || {};
  const name = data.name || data.toolName || data.tool || call.name || '';
  return typeof name === 'string' && name ? name : 'tool';
}

/** 工具调用 id：`data.callId` 为主，兼容 call 对象内字段。 */
function toolCallIdOf(event) {
  const data = (event && event.data) || {};
  const call = data.call || {};
  return data.callId || data.callID || call.callId || call.id || '';
}

/** JS 字符串 \s 覆盖的空白（用于流式归一化，免得对几 MB 的字符串先 replace 再截断）。 */
function isJsSpace(code) {
  return code === 32 || (code >= 9 && code <= 13) || code === 0xa0 || code === 0x1680
    || (code >= 0x2000 && code <= 0x200a) || code === 0x2028 || code === 0x2029
    || code === 0x202f || code === 0x205f || code === 0x3000 || code === 0xfeff;
}

/**
 * 把若干段文本按原 briefOf 语义归一化并截断到 max（超长加 …）。
 * 原实现先对整段做 `replace(/\s+/g,' ').trim()` 再 slice：工具结果常有数 MB，
 * 每次轮询都为前 500 字扫描 + 复制全文（CPU 采样热点 briefOf）。
 * 这里边扫边收，攒够 max+1 个归一化字符就直接停；结果与旧实现逐字符一致。
 * @param {string[]} pieces 按顺序喂入的文本段（段间视为空白，等价 join('\n')）
 */
function boundedBrief(pieces, max) {
  let out = '';
  let pendingSpace = false;
  for (const piece of pieces) {
    for (let i = 0; i < piece.length; i += 1) {
      const code = piece.charCodeAt(i);
      if (isJsSpace(code)) {
        if (out.length > 0) pendingSpace = true;
        continue;
      }
      if (pendingSpace) {
        pendingSpace = false;
        out += ' ';
        if (out.length > max) return `${out.slice(0, max)}…`;
      }
      out += piece[i];
      if (out.length > max) return `${out.slice(0, max)}…`;
    }
    // 段与段之间是 join('\n')：换行属于空白，交给下一段的首字符触发 pendingSpace
    if (out.length > 0) pendingSpace = true;
  }
  return out;
}

/** 任意值 → 短摘要（对象 JSON 化；超长截断），给工具参数/结果卡片用。 */
function briefOf(value, max) {
  let text = '';
  if (typeof value === 'string') text = value;
  else if (value !== undefined && value !== null) {
    try { text = JSON.stringify(value); } catch { text = String(value); }
  }
  if (typeof text !== 'string') text = String(text || '');
  return boundedBrief([text], max);
}

/** tool/result 的 message.content（块数组）→ 纯文本摘要。 */
function resultBrief(message, max) {
  if (!message) return '';
  const parts = Array.isArray(message.content) ? message.content : [];
  const texts = [];
  for (const part of parts) {
    if (!part) continue;
    if (part.type === 'text' && typeof part.text === 'string') texts.push(part.text);
    else if (part.type === 'image') texts.push('[图片]');
  }
  if (!texts.length) return '';
  return boundedBrief(texts, max);
}

/** 给缓存限额用的粗略字符量估算（只统计字符串长度，足够判断占用）。 */
function estimateValueChars(value, depth = 0) {
  if (typeof value === 'string') return value.length;
  if (!value || typeof value !== 'object' || depth > 5) return 0;
  let total = 0;
  for (const key of Object.keys(value)) total += estimateValueChars(value[key], depth + 1);
  return total;
}

/**
 * 可增量喂事件的精简器（2026-12-16 性能改造）：
 * 每次 Host /hub/session-events 轮询都从头 compact 整个会话（长会话几万条事件、
 * 几十 MB 文本），1.2s/4s 一次的轮询把堆打满 → V8 OOM。把状态保留下来，
 * 后续只喂追加的新事件（ingest(events, startIndex)），历史事件只算一次。
 * 输出与旧版 compactSessionEvents 逐字段一致。
 */
export function createSessionCompactor() {
  const out = [];
  const blocks = new Map();     // stepKey -> Map(index -> {type, text})
  const consumed = new Set();   // 已被 assistant/message 消费的 stepKey
  const callIdBySeq = new Map(); // tool/call seq -> callId（给不带 callId 的 tool/result 配对）
  let lastKey = '';
  let lastSeq = 0;
  let processed = 0;            // 已消化到 source 的哪个下标（非 seq）
  let lastRawSeq = 0;           // 已消化的源事件最大 seq（含 chunk 事件）
  let estimatedChars = 0;       // out 里的粗略字符量，缓存限额用

  const keyOf = (data) => {
    if (data && data.turn !== undefined && data.step !== undefined) return `${data.turn}:${data.step}`;
    return lastKey;
  };
  const bucketOf = (key) => {
    if (!blocks.has(key)) blocks.set(key, new Map());
    return blocks.get(key);
  };
  const append = (key, index, type, text, replace) => {
    const map = bucketOf(key);
    const previous = map.get(index);
    if (replace) {
      map.set(index, { type, text });
      return;
    }
    map.set(index, {
      type: previous && previous.type ? previous.type : type,
      text: `${previous ? previous.text : ''}${text}`,
    });
  };
  const textOfStep = (key) => {
    const map = blocks.get(key);
    if (!map) return '';
    return [...map.entries()]
      .sort((a, b) => Number(a[0]) - Number(b[0]))
      .filter(([, block]) => block.type === 'text')
      .map(([, block]) => block.text)
      .join('')
      .trim();
  };
  const emit = (event, type, data) => {
    const seq = Number(event.seq);
    const entry = { type, seq: Number.isFinite(seq) ? seq : out.length, time: Number(event.time) || 0 };
    if (data !== undefined) {
      entry.data = data;
      estimatedChars += 96 + estimateValueChars(data);
    } else {
      estimatedChars += 48;
    }
    out.push(entry);
    if (Number.isFinite(seq) && seq > lastSeq) lastSeq = seq;
  };

  const ingest = (events, startIndex = 0) => {
    const source = Array.isArray(events) ? events : [];
    for (let cursor = startIndex; cursor < source.length; cursor += 1) {
      const event = source[cursor];
      processed = cursor + 1;
      const rawSeq = Number(event && event.seq);
      if (Number.isFinite(rawSeq)) lastRawSeq = rawSeq;
    if (!event || typeof event.type !== 'string') continue;
    const data = event.data || {};
    // lastSeq 记「已读到哪个位置」= 源事件的最大 seq（chunk 事件虽不回传，也算读过）
    const sourceSeq = Number(event.seq);
    if (Number.isFinite(sourceSeq) && sourceSeq > lastSeq) lastSeq = sourceSeq;

    if (event.type === 'assistant/chunk') {
      const chunk = data.chunk || {};
      if (data.turn !== undefined && data.step !== undefined) lastKey = `${data.turn}:${data.step}`;
      if (chunk.type === 'block-end' && chunk.block && typeof chunk.block.text === 'string') {
        // block-end 是整块全文（权威版）：覆盖，避免与增量 chunk 叠加成双份
        append(lastKey, String(chunk.index === undefined ? 0 : chunk.index), String(chunk.block.type || 'text'), chunk.block.text, true);
      }
      continue;
    }

    if (event.type === 'text-chunks' || event.type === 'reasoning-chunks') {
      if (data.turn !== undefined && data.step !== undefined) lastKey = `${data.turn}:${data.step}`;
      const texts = Array.isArray(data.texts) ? data.texts.join('') : '';
      if (texts) append(lastKey, String(data.index === undefined ? 0 : data.index), event.type === 'text-chunks' ? 'text' : 'reasoning', texts, false);
      continue;
    }

    if (event.type === 'user/message') {
      const message = data.message || data;
      const source_ = message.source || {};
      // 插件注入的提醒/协议不是用户发的话，与客户端 eventText 同口径过滤
      if (source_.kind && source_.kind !== 'user') continue;
      const text = messageParts(message).text;
      if (!text) continue;
      emit(event, 'user/message', {
        message: { role: 'user', content: [{ type: 'text', text }] },
      });
      continue;
    }

    if (event.type === 'assistant/message') {
      const direct = data.message;
      const usage = direct && direct.usage ? direct.usage : data.usage;
      const parts = messageParts(direct);
      const key = keyOf(data);
      let text = parts.text;
      if (!text) text = textOfStep(key);
      if (!text) text = streamText(data.stream);
      // 思考过程：优先取 message.content 里的 reasoning 块（真实日志形态），
      // 其次取本步攒下的 chunk 块（读过即清，同一步第二条消息不重复带）
      let reasoning = parts.reasoning;
      const stepMap = blocks.get(key);
      if (!reasoning && stepMap) {
        reasoning = [...stepMap.entries()]
          .filter(([, block]) => block.type === 'reasoning')
          .map(([, block]) => block.text).join('').trim();
      }
      if (stepMap) {
        for (const [index, block] of [...stepMap.entries()]) {
          if (block.type === 'reasoning') stepMap.delete(index);
        }
      }
      reasoning = briefOf(reasoning, 4000);
      if (!text && !reasoning) continue;
      consumed.add(key);
      // 只有思考、没有正文的步骤（工具调用轮常见）：单独发一条 reasoning 事件，
      // 客户端渲染成「💭 思考」折叠块，不伪造空气泡。
      if (!text) {
        emit(event, 'assistant/reasoning', { reasoning });
        continue;
      }
      const outputTokens = usage ? Number(usage.outputTokens) : NaN;
      emit(event, 'assistant/message', {
        message: { role: 'assistant', content: [{ type: 'text', text }] },
        ...(reasoning ? { reasoning } : {}),
        ...(Number.isFinite(outputTokens) && outputTokens > 0 ? { usage: { outputTokens } } : {}),
      });
      continue;
    }

    if (event.type === 'step/start') {
      emit(event, 'step/start');
      continue;
    }

    if (event.type === 'tool/call') {
      // arguments 是对象（agent-loop appendToolCall：{turn,step,callId,name,arguments}）→ 短摘要
      const callId = toolCallIdOf(event);
      const callSeq = Number(event.seq);
      if (Number.isFinite(callSeq) && callId) callIdBySeq.set(callSeq, callId);
      emit(event, 'tool/call', {
        callId,
        name: toolNameOf(event),
        ...(data.arguments !== undefined ? { args: briefOf(data.arguments, 300) } : {}),
      });
      continue;
    }

      if (event.type === 'tool/result') {
        const message = data.message;
        const brief = resultBrief(message, 500);
        // 真实 tool/result 不带 callId（只有 message），配对信息在事件级 sourceEventSeqs
        const seqs = Array.isArray(event.sourceEventSeqs) ? event.sourceEventSeqs : [];
        const callSeq = seqs.length ? Number(seqs[0]) : NaN;
        const viaSeq = seqs.length ? callIdBySeq.get(Number(seqs[0])) : undefined;
        emit(event, 'tool/result', {
          callId: toolCallIdOf(event) || viaSeq || '',
          // 精简 payload 里没有事件级 sourceEventSeqs，把配对用的 call seq 压进 data
          ...(Number.isFinite(callSeq) ? { callSeq } : {}),
          ...(brief ? { brief } : {}),
          ...(message && message.isError ? { error: true } : {}),
        });
      }
    }
  };

  // 最后一步还没等到 assistant/message 落幕时，把已到的文本给客户端做「生成中」预览
  const finish = () => {
    const streaming = lastKey && !consumed.has(lastKey) ? textOfStep(lastKey) : '';
    return { events: out, lastSeq, streaming };
  };
  /** 供缓存做容量统计：processed = 已消化的原始事件数。 */
  const state = () => {
    let blockChars = 0;
    for (const map of blocks.values()) {
      for (const block of map.values()) {
        if (block && typeof block.text === 'string') blockChars += block.text.length;
      }
    }
    return { processed, lastRawSeq, estimatedChars: estimatedChars + blockChars };
  };
  return { ingest, finish, state };
}

/**
 * 原始事件 → 客户端可渲染的精简事件（`user/message` / `assistant/message` /
 * `step/start` / `tool/call` / `tool/result`），其余类型丢弃（工具输出等正文太大，
 * 分列只看消息与分步耗时）。
 * 2026-12-16：已排好序的原始数组不再 slice+sort 全量复制（长会话这一步也要数组×2）；
 * 只有真的乱序才拷贝排序。返回的 events 仍是新数组，与旧版一致。
 * @param {Array<object>} events 原始事件（按 seq 升序；顺序不对这里会排）。
 * @returns {{events: Array<object>, lastSeq: number, streaming: string}}
 */
export function compactSessionEvents(events) {
  const source = Array.isArray(events) ? events : [];
  let ordered = source;
  let sorted = true;
  let previous = -Infinity;
  for (const event of source) {
    const seq = Number(event && event.seq) || 0;
    if (seq < previous) { sorted = false; break; }
    previous = seq;
  }
  if (!sorted) {
    ordered = source.slice();
    ordered.sort((a, b) => (Number(a && a.seq) || 0) - (Number(b && b.seq) || 0));
  }
  const compactor = createSessionCompactor();
  compactor.ingest(ordered);
  return compactor.finish();
}

/**
 * 读一个会话的原始事件池：活会话走内存，冷会话走 `sessionController.inspect`
 * （只读持久层，不 resume agent）。
 * @param {object} ctx Host cordis 上下文。
 * @param {string} sessionId 会话 id。
 * @returns {Promise<{events: Array<object>, live: boolean}>}
 */
export async function readSessionEvents(ctx, sessionId) {
  const id = String(sessionId || '').trim();
  if (!id) return { events: [], live: false };
  const pools = [];
  const collect = (value) => {
    if (Array.isArray(value)) { pools.push(value); return true; }
    if (value && Array.isArray(value.entries)) { pools.push(value.entries); return true; }
    return false;
  };

  let live = false;
  try {
    const store = ctx.get('sessions');
    const attached = store && typeof store.get === 'function' ? store.get(id) : undefined;
    if (attached) {
      if (!collect(attached.events) && typeof attached.snapshotEvents === 'function') collect(attached.snapshotEvents());
      live = pools.length > 0;
    }
  } catch { /* 拿不到活会话就当冷的处理 */ }

  if (!live) {
    try {
      const controller = ctx.get('sessionController');
      if (controller && typeof controller.inspect === 'function') {
        const info = await controller.inspect(id);
        for (const candidate of [info && info.events, info && info.entries, info && info.prefix, info && info.record && info.record.events]) {
          if (collect(candidate)) break;
        }
      }
    } catch { /* 会话不存在 / 读不到 → 空池 */ }
  }

  return { events: pools[0] || [], live };
}

// ---------------------------------------------------------------------------
// 有界增量缓存（2026-12-16 OOM 修复）
//
// 背景：Host 进程 heapUsed 涨到 3.6GB（上限 ~3.9GB）后 OOM 退出码 134；CPU 采样
// 最热 JS 路径是 /hub/session-events → compactSessionEvents → briefOf。分列每
// 1.2s（运行）/4s（空闲）带 since 轮询，旧实现每次都把整个会话从头重建一遍，
// 即使 since 之后一条新事件都没有。这里按会话缓存精简器状态，只消化追加的新
// 事件；同时给缓存设硬上限（条数 + 估算字符量），不拿内存换 CPU 又把堆撑爆。
// 边界：原始事件只追加/尾部变化；回缩（会话重建/压缩）或边界 seq 对不上时整条重建。
// ---------------------------------------------------------------------------
const COMPACT_CACHE_MAX_SESSIONS = 16;
const COMPACT_CACHE_MAX_TOTAL_CHARS = 24_000_000; // 约 48MB（UTF-16）
const COMPACT_CACHE_MAX_ENTRY_CHARS = 12_000_000;
const compactCache = new Map(); // sessionId -> { compactor, rawCount, rawTailSeq, result, version, chars }
let compactCacheHits = 0;
let compactCacheMisses = 0;
let compactCacheRebuilds = 0;
let compactCacheIngests = 0;

/** 测试/应急用：清掉全部缓存。 */
export function clearSessionCompactionCache() {
  compactCache.clear();
  compactCacheHits = 0;
  compactCacheMisses = 0;
  compactCacheRebuilds = 0;
  compactCacheIngests = 0;
}

/** 缓存命中/重建/字符量统计（诊断/测试用）。 */
export function getSessionCompactionCacheStats() {
  let chars = 0;
  const entries = [];
  for (const [id, entry] of compactCache.entries()) {
    chars += entry.chars;
    entries.push({
      id,
      rawCount: entry.rawCount,
      version: entry.version,
      chars: entry.chars,
      events: entry.result ? entry.result.events.length : 0,
    });
  }
  return {
    sessions: compactCache.size,
    chars,
    hits: compactCacheHits,
    misses: compactCacheMisses,
    rebuilds: compactCacheRebuilds,
    ingests: compactCacheIngests,
    entries,
  };
}

/**
 * `compactSessionEvents` 的有界增量版本。缓存键是会话 id；events 必须是该会话的
 * 完整原始事件数组（只追加）。返回与 compactSessionEvents(events) 相同结构。
 * @param {string} sessionId
 * @param {Array<object>} events
 */
export function compactSessionEventsCached(sessionId, events) {
  const key = String(sessionId || '');
  const raw = Array.isArray(events) ? events : [];
  // 2026-12-16 实测（/sync/health）：侧栏探针对上百个不存在/不存在的会话 id 发出
  // 空事件请求，旧版把「空结果」也当缓存条目塞进 16 格 LRU → 400+ 次空 miss 把
  // 两个真正有内容的大会话（36,645 条原始事件 / 17,512 条精简事件 / 7M 字符）
  // 反复挤出缓存，每次轮询又重新 ingest 全量，堆继续飙到 3.7GB。空结果不值得缓存。
  if (raw.length === 0) {
    if (key) {
      const stale = compactCache.get(key);
      if (stale) compactCache.delete(key);
    }
    return { events: [], lastSeq: 0, streaming: '' };
  }
  let entry = key ? compactCache.get(key) : undefined;
  if (entry) {
    const boundarySeq = entry.rawCount > 0
      ? (Number(raw[entry.rawCount - 1] && raw[entry.rawCount - 1].seq) || 0)
      : 0;
    if (entry.rawCount > raw.length || boundarySeq !== entry.rawTailSeq) {
      // 日志回缩 / 被替换（会话重建或压缩）：旧状态作废，重新消化。
      compactCache.delete(key);
      entry = undefined;
      compactCacheRebuilds += 1;
    }
  }
  if (!entry) {
    entry = { compactor: createSessionCompactor(), rawCount: 0, rawTailSeq: 0, result: null, version: 0, chars: 0 };
    if (key) compactCacheMisses += 1;
  } else {
    compactCacheHits += 1;
  }

  const before = entry.compactor.state();
  if (raw.length > before.processed) {
    entry.compactor.ingest(raw, before.processed);
    entry.rawCount = raw.length;
    entry.rawTailSeq = raw.length ? (Number(raw[raw.length - 1] && raw[raw.length - 1].seq) || 0) : 0;
    entry.result = null;
    compactCacheIngests += 1;
  }
  if (!entry.result) {
    entry.result = entry.compactor.finish();
    entry.version += 1;
    entry.chars = entry.compactor.state().estimatedChars;
  }

  if (key) {
    // 刚重建/更新过的放回 LRU 尾部。
    if (compactCache.get(key) === entry) compactCache.delete(key);
    if (entry.chars <= COMPACT_CACHE_MAX_ENTRY_CHARS) {
      compactCache.set(key, entry);
      let total = 0;
      for (const item of compactCache.values()) total += item.chars;
      while (compactCache.size > COMPACT_CACHE_MAX_SESSIONS
        || (total > COMPACT_CACHE_MAX_TOTAL_CHARS && compactCache.size > 1)) {
        const oldestKey = compactCache.keys().next().value;
        const oldest = compactCache.get(oldestKey);
        compactCache.delete(oldestKey);
        total -= (oldest && oldest.chars) || 0;
      }
    }
  }
  return entry.result;
}

/**
 * 从原始事件里找「started subagent <childId>」工具结果（父子反查用）。
 * 原先每次全量 compactSessionEvents 再遍历 tool/result；只需对 tool/result
 * 做有界 brief，没必要为其它事件建摘要（该扫描每 5 分钟遍历全部会话）。
 * @param {Array<object>} events 原始事件
 * @returns {string[]} 子会话 id（按源事件顺序，可能重复）
 */
export function collectSubagentStarts(events) {
  const found = [];
  if (!Array.isArray(events)) return found;
  for (const event of events) {
    if (!event || event.type !== 'tool/result') continue;
    const message = event.data && event.data.message;
    const brief = resultBrief(message, 500);
    if (!brief) continue;
    const m = brief.match(/^started subagent ([0-9a-f-]{8,})/);
    if (m) found.push(m[1]);
  }
  return found;
}
