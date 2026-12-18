/**
 * 自动换壳（会话轮转）的纯策略与交接摘要拼装（2026-12-16 用户令）。
 *
 * 背景：DSH Host 堆硬上限 4,192MB；单会话日志只追加，DSH 解析后字符串膨胀 8~10 倍。
 * 旧机制只是 80MB 压缩日志 / 800 轮时发「提醒」，本会话 637 轮 / 15MB 压缩（解压 ~92MB）
 * 从未触发；等 80MB 压缩时堆早已爆。现在改成真正自动换壳，并在更早的信号上触发：
 *   - 轮次：默认 600（配置只能调小，不可高于 600）
 *   - 解压体积：默认 64MB（比压缩体积更接近 DSH 真实读取量）
 *   - 压缩体积：默认 32MB（兜底；旧值 80MB 太晚）
 *   - Host 堆：默认关闭（shellSwitchHeapMB>0 才启用，且本会话 ≥heapMinTurns 轮）
 * 任一命中即轮到新壳；旧壳归档。
 * 2026-12-16 晚紧急收敛：全局堆触发会让「换壳→重启→自动续跑拉回其他大会话→堆又高」
 * 连锁成每几分钟重启一次（用户感知为 DSH 老是闪退），默认改为只按本会话自身规模触发；
 * 是否允许自动重启看门狗默认也改为关闭（见 runtime 的 shellSwitchAutoRestart）。
 */

export const SHELL_ROTATION_MAX_TURNS = 600;

export const DEFAULT_SHELL_ROTATION = Object.freeze({
  turns: SHELL_ROTATION_MAX_TURNS,
  decompressedMB: 64,
  compressedMB: 32,
  heapUsedMB: 0,
  heapMinTurns: 120,
});

function positive(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

function nonNegative(value, fallback) {
  if (value === undefined || value === null || value === '') return fallback;
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? n : fallback;
}

/** 读取配置；轮次阈值硬上限 600（用户令 ≤600）。 */
export function shellRotationConfig(config = {}) {
  return {
    turns: Math.min(SHELL_ROTATION_MAX_TURNS, Math.max(1, Math.floor(positive(config.shellSwitchTurns, DEFAULT_SHELL_ROTATION.turns)))),
    decompressedMB: positive(config.shellSwitchDecompressedMB, DEFAULT_SHELL_ROTATION.decompressedMB),
    compressedMB: positive(config.shellSwitchCompressedMB, DEFAULT_SHELL_ROTATION.compressedMB),
    // 0 = 关闭全局堆触发；要启用以显式配置 shellSwitchHeapMB > 0。
    heapUsedMB: nonNegative(config.shellSwitchHeapMB, DEFAULT_SHELL_ROTATION.heapUsedMB),
    heapMinTurns: Math.max(1, Math.floor(positive(config.shellSwitchHeapMinTurns, DEFAULT_SHELL_ROTATION.heapMinTurns))),
  };
}

/** 「项目 · 成员」规范化：只接管常驻成员本体，不接管带「｜」的分身/分诊线。 */
export function parsePersistentMemberTitle(title) {
  const raw = String(title || '').trim();
  const at = raw.lastIndexOf(' · ');
  if (at <= 0) return null;
  const project = raw.slice(0, at).trim();
  let member = raw.slice(at + 3).trim();
  if (!project || !member) return null;
  if (member.includes('｜')) return null;
  // 去掉偶发的「（旧壳 …）」尾缀不在这里猜；只接受干净的角色名。
  return { project, member, title: `${project} · ${member}` };
}

export function evaluateShellRotation(metrics = {}, thresholds = DEFAULT_SHELL_ROTATION) {
  const turns = Math.max(0, Math.floor(Number(metrics.turns) || 0));
  const compressedBytes = Math.max(0, Number(metrics.compressedBytes) || 0);
  const decompressedBytes = Math.max(0, Number(metrics.decompressedBytes) || 0);
  const hostHeapBytes = Math.max(0, Number(metrics.hostHeapUsedBytes) || 0);
  const compressedMB = compressedBytes / 1024 ** 2;
  const decompressedMB = decompressedBytes / 1024 ** 2;
  const hostHeapMB = hostHeapBytes / 1024 ** 2;
  const cfg = { ...DEFAULT_SHELL_ROTATION, ...(thresholds || {}) };
  const reasons = [];
  if (turns >= cfg.turns) reasons.push(`turns ${turns} ≥ ${cfg.turns}`);
  if (decompressedMB >= cfg.decompressedMB) reasons.push(`decompressed ${decompressedMB.toFixed(1)}MB ≥ ${cfg.decompressedMB}MB`);
  if (compressedMB >= cfg.compressedMB) reasons.push(`compressed ${compressedMB.toFixed(1)}MB ≥ ${cfg.compressedMB}MB`);
  if (cfg.heapUsedMB > 0 && turns >= cfg.heapMinTurns && hostHeapMB >= cfg.heapUsedMB) {
    reasons.push(`hostHeap ${hostHeapMB.toFixed(0)}MB ≥ ${cfg.heapUsedMB}MB (turns ${turns} ≥ ${cfg.heapMinTurns})`);
  }
  return {
    due: reasons.length > 0,
    reasons,
    metrics: {
      turns,
      compressedMB: Number(compressedMB.toFixed(2)),
      decompressedMB: Number(decompressedMB.toFixed(2)),
      hostHeapMB: Number(hostHeapMB.toFixed(0)),
    },
  };
}

/** 从「最近几条助手回复」构造新壳开场交接；只保留尾部，防止再次带进巨量历史。 */
export function buildRotationHandoff(info = {}) {
  const texts = (Array.isArray(info.recentAssistantTexts) ? info.recentAssistantTexts : [])
    .map((t) => String(t || '').trim())
    .filter(Boolean);
  const maxChars = Math.max(1200, Math.min(16000, Number(info.maxChars) || 10000));
  const picked = [];
  let used = 0;
  for (let i = texts.length - 1; i >= 0; i -= 1) {
    const left = maxChars - used;
    if (left <= 80) break;
    const piece = texts[i].length > left ? texts[i].slice(texts[i].length - left) : texts[i];
    picked.unshift(piece);
    used += piece.length;
  }
  const summary = picked.join('\n\n---（上一条回复）---\n\n') || '（旧壳没有可摘录的正文；请以归档日志与任务线记录为准）';
  return [
    '【自动换壳交接】',
    `你是「${info.project || '?'} · ${info.member || '?'}」的新壳（${info.newSession || '新会话'}）。`,
    `旧壳 ${info.oldSession || '?'} 已因阈值自动轮转并归档：${(info.reasons || []).join('；') || '达到轮转条件'}。`,
    '身份与任务线绑定已同步指向本会话；旧壳日志仍可归档恢复，不要把它重新设为当前壳。',
    '下面是从旧壳带出的最近助手回复，作为继续工作的交接背景。请简短确认已接手，等待用户下一步；不要重复已经完成的工作。',
    '',
    summary,
  ].join('\n');
}
