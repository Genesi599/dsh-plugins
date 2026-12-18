# dsh-sync-bridge

AI-Agent-Hub 的**跨机 git 同步**（默认关闭）。

## 做什么

把 `.hub/` 下的项目状态（黑板、任务台账、分身交接档案）通过一个 git remote 在多台机器之间镜像。
不启动就完全不工作，所以默认安全。

## 导出

`tokenPath` / `ensureToken` / `validateMemberName` / `scanConversation` / `toMessages` / `startSyncBridge`

## 启用

本包**不会自动启动**。在 profile 的 patch 里显式调用：

```js
import { startSyncBridge } from 'dsh-sync-bridge';
export function apply(ctx) {
  startSyncBridge(ctx, { remote: 'origin', branch: 'hub-state' });
}
```

## 依赖

- `dsh-hub-core`（peer，定位 `.hub/` 路径）
- `git` 可执行文件

## 状态

2026-11-09 从 `hub-desktop-ui/lib/sync-bridge.js` 整文件搬出（102891 bytes）。
当前 Hub Desktop 仍在用自己的那份副本；下一步会改成 import 本包后删除重复实现。

## License

MIT
