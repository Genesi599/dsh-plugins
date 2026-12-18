/**
 * memory-recall —— 对 `memory/**\/*.md` 建 BM25 关键词索引并按需召回。
 *
 * 背景（2026-12-14）：记忆库已到 565 文件 / 3.72M 字符，但每轮唯一进上下文的是
 * 113 个 hook 的"规则提醒"，**记忆内容本身从不进上下文**——agent 必须自觉去 Read，
 * 长会话压缩后连"去读记忆"那句都被挤掉，于是"记了却忘"。
 *
 * 设计取舍（实测支撑）：
 * - 全量重建 565 文件 / 3.72M 字符 = **461 ms**（读 57 + 索引 404），所以索引**不落盘**：
 *   落盘只会引入"索引 vs md 不一致"的新故障面，重建更快。
 * - 变更检测用 `(path, mtimeMs, size)` 指纹；变了就让缓存失效，变更文件 >30% 直接全量重建。
 * - 中文没有空格：用**单字 + 二元词**（bigram）双粒度，拉丁词按 /[a-z0-9_]{2,}/ 切。
 *
 * 纯函数 + 进程级缓存，不依赖网络/模型/外部服务。
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const CJK = /[\u4e00-\u9fff]/;
const LATIN = /[a-z0-9_]{2,}/g;

/** 把一段文本切成检索 token（中文单字 + 中文二元词 + 拉丁词）。 */
export function tokenize(text) {
  const src = String(text || '').toLowerCase();
  const tokens = [];
  for (const m of src.matchAll(LATIN)) tokens.push(m[0]);
  const cjk = [];
  for (const ch of src) {
    if (CJK.test(ch)) {
      tokens.push(ch);
      cjk.push(ch);
    } else {
      cjk.push('');
    }
  }
  // 二元词：只在连续中文串内部生成
  let prev = '';
  for (const ch of src) {
    if (CJK.test(ch)) {
      if (prev && CJK.test(prev)) tokens.push(prev + ch);
      prev = ch;
    } else {
      prev = '';
    }
  }
  return tokens;
}

/** 递归列出 memory 目录下的所有 md 文件。 */
function listMarkdown(root) {
  const out = [];
  const walk = (dir) => {
    let entries = [];
    try { entries = readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const e of entries) {
      const full = join(dir, e.name);
      if (e.isDirectory()) walk(full);
      else if (e.name.endsWith('.md')) out.push(full);
    }
  };
  walk(root);
  return out;
}

/** 按 `## 标题` 把文件切成块；记下行号，便于回读原文。 */
export function chunkMarkdown(absPath, text, rootDir) {
  const lines = text.split('\n');
  const rel = relative(rootDir, absPath).replace(/\\/g, '/');
  // frontmatter（name/description）是高权重元数据：把文件名与描述也塞进块文本，
  // 否则「文件名就是答案」的查询（如 executor_crash）召不回来。
  const fm = /^---\n([\s\S]*?)\n---/.exec(text);
  const metaLine = fm
    ? fm[1].split('\n')
      .filter((l) => /^(name|description):/.test(l))
      .map((l) => l.replace(/^(name|description):\s*/, ''))
      .join(' ')
    : '';
  const pathWords = rel.replace(/\.md$/, '').split(/[/_\-.]/).filter(Boolean).join(' ');
  const header = `${pathWords} ${metaLine}`.trim();
  const chunks = [];
  let cur = { path: rel, line: 1, heading: rel, lines: [] };
  const push = () => {
    const body = cur.lines.join('\n').trim();
    if (body) chunks.push({ path: cur.path, line: cur.line, heading: cur.heading, text: body });
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^##\s+/.test(line)) {
      push();
      cur = { path: rel, line: i + 1, heading: line.replace(/^##\s+/, '').trim(), lines: [line] };
    } else {
      cur.lines.push(line);
    }
  }
  push();
  // 每个块都带上文件级 header（文件名 + frontmatter 描述），权重靠 heading 命中规则吃
  for (const c of chunks) c.header = header;
  return chunks;
}

/**
 * 索引构建：读全部 md → 切块 → 统计 df/tf/length。
 * @returns {{chunks: object[], df: Map<string, number>, avgLen: number, fingerprint: object}}
 */
export function buildIndex(rootDir) {
  const files = listMarkdown(rootDir);
  const chunks = [];
  const df = new Map();
  const fingerprint = {};
  let totalLen = 0;
  for (const file of files) {
    let text = '';
    let st = null;
    try {
      text = readFileSync(file, 'utf8');
      st = statSync(file);
    } catch { continue; }
    fingerprint[file] = `${st.mtimeMs}:${st.size}`;
    for (const chunk of chunkMarkdown(file, text, rootDir)) {
      const tokens = tokenize(`${chunk.heading}\n${chunk.header}\n${chunk.text}`);
      const tf = new Map();
      for (const t of tokens) tf.set(t, (tf.get(t) || 0) + 1);
      for (const t of tf.keys()) df.set(t, (df.get(t) || 0) + 1);
      chunk.tf = tf;
      chunk.len = tokens.length || 1;
      totalLen += chunk.len;
      chunks.push(chunk);
    }
  }
  return { chunks, df, avgLen: chunks.length ? totalLen / chunks.length : 1, fingerprint, rootDir };
}

/** 指纹比对：返回 true 表示索引仍然新鲜（不需要重建）。 */
export function indexFresh(index) {
  if (!index || !index.fingerprint) return false;
  const files = listMarkdown(index.rootDir);
  if (files.length !== Object.keys(index.fingerprint).length) return false;
  for (const file of files) {
    let st = null;
    try { st = statSync(file); } catch { return false; }
    if (index.fingerprint[file] !== `${st.mtimeMs}:${st.size}`) return false;
  }
  return true;
}

/** BM25 打分检索。 */
export function search(index, query, opts = {}) {
  const top = Math.max(1, Math.min(20, Number(opts.top) || 5));
  const minScore = Number(opts.minScore) || 0;
  const K1 = 1.2;
  const B = 0.75;
  const q = tokenize(query);
  if (!q.length || !index.chunks.length) return [];
  const qset = [...new Set(q)];
  const N = index.chunks.length;
  // 查询词的 idf（用于"按信息量加权"的覆盖率：硬性关键词命中比一堆虚词命中更值钱）
  const idfOf = (term) => {
    const n = index.df.get(term) || 0;
    return Math.log(1 + (N - n + 0.5) / (n + 0.5));
  };
  const qIdf = new Map(qset.map((t) => [t, idfOf(t)]));
  const totalIdf = [...qIdf.values()].reduce((a, b) => a + b, 0) || 1;
  const scored = [];
  for (const chunk of index.chunks) {
    let score = 0;
    let matched = 0;
    let matchedIdf = 0;
    for (const term of qset) {
      const f = chunk.tf.get(term);
      if (!f) continue;
      matched += 1;
      const idf = qIdf.get(term) || 0;
      matchedIdf += idf;
      // 字段加权：标题 ×2、文件名/frontmatter ×1.6；单个汉字权重压到 0.35（噪声大）
      const heading = String(chunk.heading || '').toLowerCase();
      const header = String(chunk.header || '').toLowerCase();
      let boost = 1;
      if (heading.includes(term)) boost *= 2;
      if (header.includes(term)) boost *= 1.6;
      if (term.length === 1 && CJK.test(term)) boost *= 0.35;
      score += idf * ((f * (K1 + 1)) / (f + K1 * (1 - B + B * (chunk.len / index.avgLen)))) * boost;
    }
    if (!matched) continue;
    // 覆盖率按 idf 加权：命中"0xC0000142"这类高信息词 > 命中一堆虚词
    const coverage = matchedIdf / totalIdf;
    const final = score * (0.4 + 0.6 * coverage);
    if (final >= minScore) scored.push({ ...chunk, score: final, matched, coverage });
  }
  scored.sort((a, b) => b.score - a.score);
  // 注意：试过"文件级聚合"（同文件多块相加），实测反而降低精度——长文件块多会
  // 靠累加压过真正命中的短文件（2026-12-14 实测 top1 8/10 → 8/12）。保持块级排序。
  return scored.slice(0, top).map((c) => ({
    path: c.path,
    line: c.line,
    heading: c.heading,
    score: Math.round(c.score * 100) / 100,
    coverage: Math.round(c.coverage * 100) / 100,
    snippet: c.text.replace(/^##\s+.*\n?/, '').replace(/\s+/g, ' ').trim().slice(0, 200),
  }));
}

/** 进程级缓存：同一 root 只保留一份索引，指纹变了自动重建。 */
const cache = new Map();

/**
 * 别名表（阶段 2）：`memory/.recall-aliases.json`，形如
 * `{"换壳": ["rebind", "轮转", "sessionId"], "忘": ["记忆", "recall"]}`。
 * 查询里出现 key 就把对应别名追加进查询词——专治"概念问法 miss 词面写法"。
 * 文件按 mtime+size 缓存；不存在或解析失败就退化为不扩展（不报错）。
 */
const ALIAS_FILE = '.recall-aliases.json';
let aliasCache = { key: '', map: null };

function loadAliases(rootDir) {
  const file = join(rootDir, ALIAS_FILE);
  try {
    if (!existsSync(file)) return null;
    const st = statSync(file);
    const key = `${st.mtimeMs}:${st.size}`;
    if (aliasCache.key === key) return aliasCache.map;
    const map = JSON.parse(readFileSync(file, 'utf8'));
    aliasCache = { key, map };
    return map;
  } catch {
    return null;
  }
}

/** 把别名展开进查询串；返回 { query, added }。 */
export function expandQuery(rootDir, query) {
  const raw = String(query || '');
  const map = loadAliases(rootDir);
  if (!map) return { query: raw, added: [] };
  const added = [];
  for (const [key, values] of Object.entries(map)) {
    if (!key || !raw.includes(key) || !Array.isArray(values)) continue;
    for (const v of values) {
      const word = String(v || '').trim();
      if (word && !raw.includes(word) && !added.includes(word)) added.push(word);
    }
  }
  return { query: added.length ? `${raw} ${added.join(' ')}` : raw, added };
}

export function getIndex(rootDir) {
  const key = String(rootDir);
  const hit = cache.get(key);
  if (hit && indexFresh(hit)) return hit;
  const built = buildIndex(key);
  cache.set(key, built);
  return built;
}

/** 便捷入口：根目录 + 查询 → top-N 片段。 */
export function recallMemory(rootDir, query, opts = {}) {
  const index = getIndex(rootDir);
  const top = Math.max(1, Math.min(20, Number(opts.top) || 5));
  const base = search(index, query, { ...opts, top: Math.max(top * 2, 10) });
  const { added } = expandQuery(rootDir, query);
  if (!added.length) return base.slice(0, top);
  // 别名**不并入主查询**（实测并入会稀释精度：8pt 那条从 HIT@2 掉到 MISS），
  // 改成"别名单独检索一轮，按 0.5 权重加到主结果上"——保留别名收益又不污染主排序。
  const extra = search(index, added.join(' '), { top: Math.max(top * 2, 10), minScore: opts.minScore });
  const merged = new Map(base.map((hit) => [`${hit.path}:${hit.line}`, { ...hit }]));
  for (const hit of extra) {
    const key = `${hit.path}:${hit.line}`;
    const cur = merged.get(key);
    if (cur) cur.score = Math.round((cur.score + 0.5 * hit.score) * 100) / 100;
    else merged.set(key, { ...hit, score: Math.round(0.5 * hit.score * 100) / 100 });
  }
  return [...merged.values()]
    .sort((a, b) => b.score - a.score)
    .slice(0, top)
    .filter((hit) => hit.score >= (Number(opts.minScore) || 0));
}

/** 诊断用：索引规模。 */
export function indexStats(index) {
  return {
    files: Object.keys(index.fingerprint).length,
    chunks: index.chunks.length,
    vocab: index.df.size,
    avgLen: Math.round(index.avgLen * 10) / 10,
  };
}
