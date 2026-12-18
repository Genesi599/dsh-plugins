/**
 * dsh-sync-bridge — AI-Agent-Hub 的跨机 git 同步（默认关闭）。
 *
 * 2026-11-09 从 hub-desktop-ui 拆出。实现整文件搬自 hub-desktop-ui/lib/sync-bridge.js
 * （原 102891 bytes，导出 tokenPath / ensureToken / validateMemberName / scanConversation /
 * toMessages / startSyncBridge）。
 *
 * 现状：**本包目前只是把实现独立出来**，Hub Desktop 仍在用它自己那份 lib/sync-bridge.js。
 * 下一步会把 hub-desktop-ui 改成 `import { startSyncBridge } from 'dsh-sync-bridge'`，
 * 届时可以删掉重复实现。
 *
 * 启用方式：本包不会自动启动同步；需要在 profile 的 patch 里显式调用 startSyncBridge(ctx, opts)。
 */
export {
  tokenPath,
  ensureToken,
  validateMemberName,
  scanConversation,
  toMessages,
  startSyncBridge,
} from './sync-bridge.js';

export const PACKAGE_VERSION = '0.1.0';
