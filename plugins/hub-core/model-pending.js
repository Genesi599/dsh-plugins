/**
 * 全局切模型的「冷会话待应用」队列（2026-12-16 OOM 事故修复）。
 *
 * 背景：sessionController.selectModel() 的实现第一行是 `resolveAgent(sessionId)`——
 * 冷会话会被从磁盘整段恢复成 live Agent（dsh-api-session-controller/lib/index.js:
 * selectModel → resolveAgent → ctx.agents.resume）。旧 /hub/switch-model 对全部
 * 未归档会话（实测 113 个）逐个调 selectModel，9 秒内把 Host 堆从 3.9GB 推到 OOM
 * （exit 134）。全局切换只应对**已 live** 的会话直接调 selectModel；冷会话在此
 * 登记待应用的选择，等它因正常使用被恢复时（agent/created）再套用，不为了换模型
 * 把它整段读进内存。
 *
 * 存储：<repo>/.hub/model-pending-selections.json（跨重启保留）。
 */
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

export function pendingModelFile(root) {
  return join(String(root || '.'), '.hub', 'model-pending-selections.json');
}

function normalizeSelection(sel) {
  if (!sel || typeof sel.provider !== 'string' || typeof sel.model !== 'string') return null;
  const provider = sel.provider.trim();
  const model = sel.model.trim();
  if (!provider || !model) return null;
  return {
    provider,
    model,
    ...(sel.reasoningEffort ? { reasoningEffort: String(sel.reasoningEffort) } : {}),
    ...(Number.isFinite(sel.at) ? { at: sel.at } : {}),
  };
}

/** 读待应用队列；文件缺失/损坏一律当空队列，不抛。 */
export function readPendingModelSelections(root) {
  const out = {};
  try {
    const file = pendingModelFile(root);
    if (!existsSync(file)) return out;
    const raw = JSON.parse(readFileSync(file, 'utf8'));
    const sessions = raw && typeof raw === 'object' && raw.sessions && typeof raw.sessions === 'object' ? raw.sessions : {};
    for (const [id, value] of Object.entries(sessions)) {
      if (!id) continue;
      const normalized = normalizeSelection(value);
      if (normalized) out[String(id)] = normalized;
    }
  } catch { /* 损坏/读不到 → 空 */ }
  return out;
}

/** 写待应用队列（原子写：tmp + rename）；空队列删除文件。返回剩余条数。 */
export function writePendingModelSelections(root, sessions) {
  const clean = {};
  for (const [id, value] of Object.entries(sessions || {})) {
    if (!id) continue;
    const normalized = normalizeSelection(value);
    if (normalized) clean[String(id)] = normalized;
  }
  const count = Object.keys(clean).length;
  const file = pendingModelFile(root);
  if (!count) {
    try { rmSync(file, { force: true }); } catch { /* ignore */ }
    return 0;
  }
  mkdirSync(dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  writeFileSync(tmp, `${JSON.stringify({ version: 1, updatedAt: Date.now(), sessions: clean }, null, 2)}\n`, 'utf8');
  renameSync(tmp, file);
  return count;
}

/** 把待应用条目转成 sessionController.selectModel / agent.model.select 的入参（不含 sessionId）。 */
export function pendingSelectionPayload(sel) {
  const normalized = normalizeSelection(sel);
  if (!normalized) return null;
  return {
    provider: normalized.provider,
    model: normalized.model,
    ...(normalized.reasoningEffort ? { reasoningEffort: normalized.reasoningEffort } : {}),
  };
}
