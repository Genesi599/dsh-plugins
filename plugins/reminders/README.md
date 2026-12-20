# dsh-hub-reminders

Injects reminder text into every turn by running **Python hook scripts** on session
events. Each script prints a JSON payload with `hookSpecificOutput.additionalContext`,
and that text is prepended to the next model step.

This is the mechanism behind "read your memory on session start", "clean up test
sessions", "state what you actually verified", and similar standing instructions: the
rules live in plain `.py` files you can edit, not in the prompt.

## Install

### Install just this plugin

```sh
dsh plugin --profile <profile> add dsh-hub-reminders
```

Replace `<profile>` with your DSH profile name (`dsh plugin --profile <name> list` lists them).
Installing this plugin alone does **not** pull in the other AI-Agent-Hub plugins — use the
suite below for the full set.


### Install the full suite

```sh
npx dsh-hub-suite            # preview first with: npx dsh-hub-suite --dry-run
```

The suite requires Node.js 18+, writes the dependencies into your DSH profile,
installs them, and registers the bundles in `dsh.profile.bundles`. Restart DeepSeek
Harness afterwards.

## Configuration

```yaml
- insert:
    - id: ai-agent-hub-reminders
      name: 'dsh-hub-reminders'
      config:
        hooksDir: ~/path/to/your/hooks   # directory holding the .py scripts
        pythonCommand: python            # interpreter (auto-detected when omitted)
        timeoutMs: 30000                 # per-script timeout
        maxBufferBytes: 1048576          # per-script output cap
        scripts:                         # allowlist — only these files run
          - session_memory_check.py
          - memory_update_reminder.py
```

`hooksDir` is optional. When it is missing or the directory has no allowed scripts,
the plugin loads normally and simply injects nothing; it does not refuse to start.
Only files named in `scripts` are executed, and a name that resolves outside
`hooksDir` is rejected.

## Script contract

A script receives `--trigger <event>` on the command line, reads the event payload as
JSON on stdin, and may print:

```json
{ "hookSpecificOutput": { "hookEventName": "UserPromptSubmit", "additionalContext": "…" } }
```

Anything else on stdout, or a non-zero exit, is ignored for injection purposes and
logged. Scripts are spawned hidden (`windowsHide`) so they never flash a console
window on Windows.

## 更新

```sh
# 升到当前主版本范围内的最新版
dsh plugin --profile <profile> update dsh-hub-reminders

# 或直接装最新版（含跨主版本）
dsh plugin --profile <profile> add dsh-hub-reminders@latest
```

用整套装的话，重跑一次即可按版本范围升级全部插件：

```sh
npx dsh-hub-suite@latest
```

**更新后必须重启 DeepSeek Harness** —— 插件在应用启动时加载。核对版本：

```sh
dsh plugin --profile <profile> list --depth 0
```

## PreToolUse 提醒的排队规则

PreToolUse hook 返回的提醒会暂存到该工具调用所属会话，等该会话下一次用户提交时随上下文注入；不会进入其它会话。同一提醒只保留一份，每个会话最多暂存 120,000 字符 / 64 条，超出时丢弃最旧的条目并注明省略数量。这样长时间自主工作的会话不会因每次工具调用反复累积同一份长规范而撑爆上下文。

## License

MIT
