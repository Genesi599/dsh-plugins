# hooks

AI-Agent-Hub 的 DSH 生命周期 hook 集合（Python）。由 `dsh-hub-reminders` 插件在
指定时机调用，**不随 npm 包分发**——插件包里只有调度器，脚本要从这里拿。

## 怎么用

1. 把本目录放到一个固定路径，例如 `C:/Users/<你>/Documents/GitHub/dsh-plugins/hooks`
2. 在 DSH profile 的 `cordis.patch.yml` 里配：

```yaml
- id: ai-agent-hub-reminders
  config:
    hooksDir: C:/Users/<你>/Documents/GitHub/dsh-plugins/hooks
    timeoutMs: 30000
    maxBufferBytes: 1048576
```

3. 重启 DSH

## 前提

- `python` 在 PATH 里（脚本用 Python 3）
- **`SCRIPT_ALLOWLIST` 硬编码在 `plugins/reminders/plugin.js` 里**，不是配置项。
  新增的 hook 文件名必须同时在 allowlist 里，否则不会被执行——
  换掉插件包里的 plugin.js 或从本仓库装 reminders 即可。

## 组成（按触发时机）

每个 hook 通常是一对文件：`<name>.py` + `<name>.json`（后者是元信息：
触发条件、注入内容、节流参数）。

部分脚本是闸门（违反规则时阻断或插入提醒），部分是提醒（注入上下文）。
