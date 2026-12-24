import { realpathSync, existsSync, appendFileSync, readFileSync } from "node:fs";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { basename, isAbsolute, join, relative, resolve } from "node:path";

export const name = "ai-agent-hub-reminders";

const SCRIPT_ALLOWLIST = Object.freeze([
    "memory_lookup_guard.py",
    "session_memory_check.py",
    "tools_registry_reminder.py",
    "report_navigation_reminder.py",
    "hpc_parallel_check.py",
    "server_data_provenance_reminder.py",
    "memory_update_reminder.py",
    "drawing_standards_check.py",
    "drawing_yh_template_required.py",
    "figure_template_attribution_guard.py",
    "fork_prompt_reminder.py",
    "imitate_figure_reminder.py",
    "image_host_reminder.py",
    "enrichment_term_check.py",
    "humanizer_reminder.py",
    "ppt_standard_check.py",
    "ppt_from_report_check.py",
    "anti_hallucination_reminder.py",
    "answer_format_reminder.py",
    "url_format_reminder.py",
    "media_link_check.py",
    "analysis_method_standards_reminder.py",
    "singlecell_proportion_method_gate.py",
    "wiki_tag_visual_gate.py",
    "wiki_gene_protein_split_gate.py",
    "wiki_title_language_gate.py",
    "analysis_read_log_first_gate.py",
    "analysis_index_update_gate.py",
    "superseded_artifact_reminder.py",
    "enrichment_template_guard.py",
    "figure_source_guard.py",
    "protein_localization_hpa.py",
    "report_plain_prose_reminder.py",
    "report_integration_guard.py",
    "species_term_consistency_reminder.py",
    "figure_text_consistency_reminder.py",
    "taskline_upkeep_reminder.py",
    "zotero_first_reminder.py",
    "email_toolchain_check.py",
    "wiki_write_reminder.py",
    "memory_route_reminder.py",
    "ai_query_reminder.py",
    "figure_split_reminder.py",
    "test_session_cleanup_reminder.py",
    "figure_change_gate_reminder.py",
    "secret_store_reminder.py",
    "office_readable_output_check.py",
    "question_difficulty_priority_reminder.py",
    "ppt_flow_standard_reminder.py",
    "hpc_compute_node_only_reminder.py",
    "cluster_vpn_connection_guide.py",
    "paper_format_standard_reminder.py",
    "literature_zotero_manage_reminder.py",
    "hooks_registry_gate.py",
    "file_search_reminder.py",
    "stelscala_schedule_live_reminder.py",
    "stelscala_task_intake_reminder.py",
    "stelscala_node_to_task_reminder.py",
    "desktop_archive_cleanup_reminder.py",
    "dsh_plot_gate.py",
    "figure_text_sync_reminder.py",
    "image_skill_reminder.py",
    "memory_freshness_check.py",
    "memory_size_gate.py",
    "report_wording_check.py",
    "defensive_writing_gate.py",
    "embedding_dotplot_template_gate.py",
    "docsify_report_entry_reminder.py",
    "report_fig_sync_reminder.py",
    "excel_file_lock_check.py",
    "ppt_file_lock_check.py",
    "docx_form_fill_check.py",
    "snakemake_workflow_reminder.py",
    "goal_rounds_default_reminder.py",
    "agent_vs_clone_reminder.py",
    "clarify_intent_before_acting.py",
    "pdf_file_lock_check.py",
    "single_current_version_guard.py",
    "board_size_compact.py",
    "subagent_taskline_guard.py",
    "no_project_files_in_hub.py",
    "figure_assembly_standard_guard.py"
]);

function textOf(message) {
  return (message?.content ?? [])
    .filter((block) => block?.type === "text" && typeof block.text === "string")
    .map((block) => block.text)
    .join("\n");
}

function directPrompt(messages) {
  const direct = [...messages].reverse().find((message) => message?.source?.kind === "user");
  return direct ? textOf(direct) : "";
}

// Session format v4 only admits producer-owned source kinds: the generic "plugin"
// wrapper was retired (v3 rows are migrated to `plugin:<name>`). Deep-freeze the
// message because the durable append requires an immutable value.
function deepFreeze(value) {
  if (value && typeof value === "object" && !Object.isFrozen(value)) {
    Object.freeze(value);
    for (const key of Object.keys(value)) deepFreeze(value[key]);
  }
  return value;
}

export function noticeMessage(text, summary) {
  return deepFreeze({
    id: randomUUID(),
    role: "user",
    content: [{ type: "text", text }],
    source: {
      kind: `plugin:${name}`,
      form: "notice",
      summary,
    },
  });
}

/**
 * PreToolUse 没有直接注入口，提醒只能先排队、等下一次 UserPromptSubmit 一起带入。
 *
 * 2026-12-20 事故：原实现用一个模块级数组接所有会话的提醒，且只在带直接用户
 * prompt 的 pre-step 才清空。长时间自主工作的会话里每次工具调用都重复压入
 * PPT/绘图等长规范，最后一条普通用户输入把上百万字符的重复提醒一次性塞成一条
 * user/message，占住上下文且大于压缩保留预算，导致自动压缩反复失败。
 *
 * 因此队列必须：① 按 agent 隔离，绝不把 A 会话的工具提醒注入 B 会话；
 * ② 同一提醒只保留一份；③ 每会话设字符和条目上限，满了先丢最旧的不同提醒。
 * @param {{maxChars?: number, maxEntries?: number}} [options]
 */
export function createPreNoteQueue(options = {}) {
  const maxChars = Math.max(1, Math.floor(options.maxChars ?? 120000));
  const maxEntries = Math.max(1, Math.floor(options.maxEntries ?? 64));
  const queues = new Map();

  const keyOf = (agentId) => typeof agentId === "string" ? agentId.trim() : "";

  function push(agentId, text) {
    const key = keyOf(agentId);
    if (!key || typeof text !== "string") return false;
    let clean = text.trim();
    if (!clean) return false;
    if (clean.length > maxChars) clean = `${clean.slice(0, maxChars)}\n…（提醒过长，已截断）`;
    let queue = queues.get(key);
    if (!queue) {
      queue = { notes: new Map(), chars: 0, omitted: 0 };
      queues.set(key, queue);
    }
    if (queue.notes.has(clean)) {
      queue.notes.set(clean, queue.notes.get(clean) + 1);
      return true;
    }
    while (queue.notes.size > 0 && (queue.chars + clean.length > maxChars || queue.notes.size >= maxEntries)) {
      const [oldest, count] = queue.notes.entries().next().value;
      queue.notes.delete(oldest);
      queue.chars -= oldest.length;
      queue.omitted += count;
    }
    queue.notes.set(clean, 1);
    queue.chars += clean.length;
    return true;
  }

  function drain(agentId) {
    const key = keyOf(agentId);
    const queue = queues.get(key);
    if (!queue) return { text: "", unique: 0, omitted: 0 };
    queues.delete(key);
    const notes = [...queue.notes.keys()];
    let omitted = queue.omitted;
    for (const count of queue.notes.values()) omitted += count - 1;
    let text = notes.join("\n\n");
    if (omitted > 0) text += `\n\n（pre-tool 通道另有 ${omitted} 条重复或较早的提醒已省略。）`;
    return { text, unique: notes.length, omitted };
  }

  function clear(agentId) {
    queues.delete(keyOf(agentId));
  }

  function stats(agentId) {
    const queue = queues.get(agentId === undefined ? "" : keyOf(agentId));
    if (agentId === undefined) return { agents: queues.size };
    return queue ? { entries: queue.notes.size, chars: queue.chars } : { entries: 0, chars: 0 };
  }

  return { push, drain, clear, stats };
}

function minimalChildEnv() {
  const names = [
    "SystemRoot", "WINDIR", "COMSPEC", "PATH", "PATHEXT",
    "USERPROFILE", "HOME", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "TEMP", "TMP", "LANG", "LC_ALL",
  ];
  const env = Object.fromEntries(names.flatMap((key) => process.env[key] === undefined ? [] : [[key, process.env[key]]]));
  // DSH_* 透传（2026-10-29 修复）：hooks（如 media_link_check.py）靠 DSH_HOME/DSH_SESSION_ID
  // 分流 DSH/Hermes 发图规则；之前最小白名单把它们剥掉，hook 在 DSH 会话里永远判定为 Hermes，
  // 注入 MEDIA:/#media: 这套 DSH 渲染不了的格式。
  for (const [key, value] of Object.entries(process.env)) {
    if (/^DSH_[A-Z0-9_]+$/.test(key)) env[key] = value;
  }
  env.PYTHONIOENCODING = "utf-8";
  env.PYTHONUTF8 = "1";
  return env;
}

export function resolveAllowedScripts(hooksDir, requested = SCRIPT_ALLOWLIST) {
  const root = realpathSync(resolve(hooksDir));
  const allowed = new Set(SCRIPT_ALLOWLIST);
  return requested.map((filename) => {
    if (basename(filename) !== filename || !allowed.has(filename)) {
      throw new Error(`ai-agent-hub-reminders: script is not allowlisted: ${filename}`);
    }
    const script = realpathSync(join(root, filename));
    const rel = relative(root, script);
    if (!rel || rel.startsWith("..") || isAbsolute(rel)) {
      throw new Error(`ai-agent-hub-reminders: script escaped hooksDir: ${filename}`);
    }
    return Object.freeze({ filename, script });
  });
}

export function parseHookResponse(stdout) {
  const raw = String(stdout ?? "").trim();
  if (!raw) return undefined;
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    return undefined;
  }
  const hso = data?.hookSpecificOutput ?? {};
  const context = hso.additionalContext ?? data?.context;
  const permitted = hso.permissionDecision ?? data?.decision;
  const denied = String(permitted ?? "").toLowerCase() === "deny";
  const text = typeof context === "string" && context.trim() ? context.trim() : "";
  if (!denied && !text) return undefined;
  return {
    context: text || undefined,
    deny: denied,
    reason: typeof (hso.permissionDecisionReason ?? data?.reason) === "string"
      ? (hso.permissionDecisionReason ?? data?.reason)
      : undefined,
  };
}

/**
 * runHook resolves the parsed response `{context, deny, reason}`. Consumers that
 * aggregate reminder text must push `response.context` (a string), never the
 * wrapper response itself: Array.join() would turn it into "[object Object]".
 */
export function hookContextText(response) {
  return response && typeof response.context === "string" ? response.context.trim() : "";
}

export function runHook(config, script, payload, signal) {
  return new Promise((resolvePromise, reject) => {
    const child = spawn(config.pythonCommand, [script], {
      cwd: config.hooksDir,
      env: minimalChildEnv(),
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    });
    const stdout = [];
    const stderr = [];
    let outputBytes = 0;
    let settled = false;
    const finish = (error, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (signal) signal.removeEventListener("abort", abort);
      error ? reject(error) : resolvePromise(value);
    };
    const abort = () => {
      child.kill();
      finish(new Error(`hook aborted: ${script}`));
    };
    const timer = setTimeout(() => {
      child.kill();
      finish(new Error(`hook timed out: ${script}`));
    }, config.timeoutMs);
    if (signal) signal.addEventListener("abort", abort, { once: true });
    child.stdout.on("data", (chunk) => {
      outputBytes += chunk.length;
      if (outputBytes > config.maxBufferBytes) {
        child.kill();
        finish(new Error(`hook output exceeded limit: ${script}`));
        return;
      }
      stdout.push(chunk);
    });
    child.stderr.on("data", (chunk) => stderr.push(chunk));
    child.on("error", (error) => finish(error));
    child.on("close", (code) => {
      if (code !== 0) {
        finish(new Error(`hook failed (${code}): ${script}: ${Buffer.concat(stderr).toString("utf8").trim()}`));
        return;
      }
      finish(undefined, parseHookResponse(Buffer.concat(stdout).toString("utf8")));
    });
    child.stdin.end(payload, "utf8");
  });
}

// —— hook 失败告警（2026-12-14 用户令「给 hook 加失败告警」）——
// Why：失败原先只走 console.warn，滚一下就没了。实测 docsify 报告 hook 因 stdin
// 按 GBK 解码而静默失效，期间用户以为"已经写成 hook 了"却始终没生效；kimi adapter
// 更是缺 import os，每次调用必抛 NameError。失败不浮到会话里，就等于没人知道 hook 死了。
// How：收集每次失败，按 30 分钟冷却去重，汇总成一条注入到模型的提醒。
const HOOK_FAILURE_COOLDOWN_MS = 30 * 60 * 1000;
const hookFailures = new Map(); // filename -> { count, reportedAt, message }

export function recordHookFailure(filename, error) {
  const message = String((error && error.message) || error || "unknown error")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 240);
  const prev = hookFailures.get(filename);
  hookFailures.set(filename, {
    count: (prev ? prev.count : 0) + 1,
    reportedAt: prev ? prev.reportedAt : 0,
    message,
  });
}

/** 取出冷却已过的失败，组成一条提醒；没有可报的返回空串。 */
export function drainHookFailures(now = Date.now()) {
  const lines = [];
  for (const [filename, info] of hookFailures) {
    if (now - info.reportedAt < HOOK_FAILURE_COOLDOWN_MS) continue;
    info.reportedAt = now;
    lines.push(`- ${filename}（累计 ${info.count} 次）：${info.message}`);
  }
  if (lines.length === 0) return "";
  return "【hook 失败告警】以下 hook 执行失败，它们本该给出的提醒本轮没有生效：\n"
    + lines.join("\n")
    + "\n多为编码 / 语法 / 依赖问题；修好前相关规则不会自动出现，别当成规则已生效。";
}

export function __resetHookFailures() {
  hookFailures.clear();
}

export function apply(ctx, rawConfig = {}) {
  try {
    return applyInner(ctx, rawConfig)
  } catch (e) {
    try {
      appendFileSync(process.env.TEMP + "/ai-agent-hub-reminders-error.txt",
        new Date().toISOString() + " APPLY-FAIL: " + (e && e.stack || e) + "\n")
    } catch {}
    throw e
  }
}

function applyInner(ctx, rawConfig = {}) {
  const config = {
    hooksDir: rawConfig.hooksDir,
    scripts: rawConfig.scripts ?? SCRIPT_ALLOWLIST,
    pythonCommand: "python",
    timeoutMs: rawConfig.timeoutMs ?? 30000,
    maxBufferBytes: rawConfig.maxBufferBytes ?? 1024 * 1024,
    sessionMemory: rawConfig.sessionMemory !== false,
  };
  // 2026-11-11 可移植性（第三方安装）：hooksDir 缺失 / 不存在 / 无脚本时**不再抛错**。
  // 原实现 `if (!config.hooksDir) throw` + `realpathSync(hooksDir)` 会让任何没配本机 hooks
  // 目录的用户一装就崩；现改为「插件正常加载、只是不跑 hook」，缺失的脚本逐个跳过
  // （部分 hook 缺失也照跑其余）。本机行为不变：hooksDir 存在且 25 个脚本齐全。
  const warn = (msg) => {
    try { ctx.logger?.warn?.(`[ai-agent-hub-reminders] ${msg}`); }
    catch { try { console.warn(`[ai-agent-hub-reminders] ${msg}`); } catch {} }
  };
  if (!config.hooksDir) {
    warn("hooksDir 未配置 —— 提醒 hook 全部跳过（插件本身正常加载）");
    return;
  }
  const hooksRoot = resolve(config.hooksDir);
  if (!existsSync(hooksRoot)) {
    warn(`hooksDir 不存在（${hooksRoot}）—— 提醒 hook 全部跳过`);
    return;
  }
  const present = config.scripts.filter((filename) => existsSync(join(hooksRoot, filename)));
  if (present.length === 0) {
    warn(`hooksDir 下没有任何白名单脚本（${hooksRoot}）—— 提醒 hook 全部跳过`);
    return;
  }
  if (present.length < config.scripts.length) {
    warn(`部分 hook 脚本缺失：应 ${config.scripts.length} 个、缺 ${config.scripts.length - present.length} 个`);
  }
  const scripts = resolveAllowedScripts(config.hooksDir, present);
  const byFilename = new Map(scripts.map((entry) => [entry.filename, entry.script]));

  const runOne = (filename, eventPayload, signal) => {
    const script = byFilename.get(filename);
    if (!script) return Promise.resolve(undefined);
    return runHook(config, script, JSON.stringify(eventPayload), signal);
  };

  // 2026-12-12：把「谁该在 tools/pre-execute 里跑」从手工白名单改为**加载时自动发现**。
  //
  // Why：白名单是手维护的常量。2026-11-16 定了 2 个，此后新写的拦截器
  // （hpc_compute_node_only_reminder.py，能发 deny）没被加进来 → 拿不到 tool_input，
  // 一直是死代码，直接在登录节点跑起了 BayesPrism。核查还发现 report_navigation_reminder.py
  // 同样能发 deny、同样没被调用；drawing_standards / humanizer / ppt_standard 三者的
  // 工具侧分支也是死的。手工名单必然随新增脚本漂移，改成按源码自动判定。
  //
  // 判据：源码里既出现 `PreToolUse` 字面量、又真的按事件名分支（而不是只在 docstring 提到）。
  // 只在插件加载时扫一次，38 个小文件，开销可忽略；相比「每次工具调用 spawn 全部 38 个 python」
  // 仍然只跑真正需要的几个。
  const PRE_TOOL_TOKEN = /PreToolUse/;
  // 兼容两种写法：按事件名分支（`!= "PreToolUse"` / `hook_event_name ... PreToolUse`），
  // 或不看事件、直接返回 permissionDecision 的纯拦截器。
  const PRE_TOOL_BRANCH = /hook_event_name[\s\S]{0,80}PreToolUse|!?={1,2}\s*["']PreToolUse["']|permissionDecision/;
  const detectPreToolScripts = () => {
    const found = [];
    for (const { filename, script } of scripts) {
      let source;
      try {
        source = readFileSync(script, "utf8");
      } catch (error) {
        warn(`读取 hook 源码失败，跳过 pre-tool 判定：${filename}: ${String(error)}`);
        continue;
      }
      if (PRE_TOOL_TOKEN.test(source) && PRE_TOOL_BRANCH.test(source)) found.push(filename);
    }
    return found;
  };
  const PRE_TOOL_SCRIPTS = Object.freeze(
    Array.isArray(config.preToolScripts) && config.preToolScripts.length > 0
      ? config.preToolScripts
      : detectPreToolScripts(),
  );
  if (PRE_TOOL_SCRIPTS.length > 0) {
    warn(`tools/pre-execute 通道启用 ${PRE_TOOL_SCRIPTS.length} 个脚本：${PRE_TOOL_SCRIPTS.join(", ")}`);
  }
  const pendingPreNotes = createPreNoteQueue();
  ctx.on("agent/disposed", ({ agent }) => pendingPreNotes.clear(agent?.id));

  ctx.on("tools/pre-execute", async (exec, next) => {
    try {
      const available = PRE_TOOL_SCRIPTS.filter((filename) => byFilename.has(filename));
      const args = exec?.arguments ?? {};
      if (available.length === 0 || !args || Object.keys(args).length === 0) return next();
      // 2026-12-20：把调用方会话 id 透传给 PreToolUse hook（只读元数据，不含对话正文）。
      // 原因：工具名/参数不足以判断调用方是不是 hub 任务线成员——内置 subagent 的入参里
      // 没有项目/成员信息。不传 id 时 hook（如 subagent_taskline_guard）无法定位调用方，
      // 只能在全局拦或放行之间二选一；透传后可按「该会话是否挂在 .hub/projects/<项目>」精确判定。
      const callerAgent = exec?.agent;
      const callerId = callerAgent && callerAgent.id !== undefined ? String(callerAgent.id) : "";
      const payload = {
        hook_event_name: "PreToolUse",
        tool_name: String(exec?.name ?? ""),
        tool_input: args,
        cwd: process.cwd(),
        ...(callerId ? { _agent_id: callerId } : {}),
      };
      const settled = await Promise.allSettled(
        available.map(async (filename) => {
          try {
            return await runOne(filename, payload, undefined);
          } catch (error) {
            recordHookFailure(filename, error);
            throw error;
          }
        }),
      );
      // 拦截优先：任一 hook 返回 deny 就直接拒绝本次工具调用（waterfall 语义：
      // 非 allow/cancel 的 decision 即被视为拒绝，见 DSH tools/pre-execute 消费者）
      const denials = [];
      for (const result of settled) {
        if (result.status !== "fulfilled" || !result.value) continue;
        const value = result.value;
        if (value.deny) denials.push(value.reason || "hook denied this tool call");
        else if (value.context) pendingPreNotes.push(callerId, value.context);
      }
      if (denials.length > 0) {
        return { kind: "deny", reason: denials.join("\n\n") };
      }
    } catch (error) {
      console.warn(`ai-agent-hub-reminders: pre-tool failed: ${String(error)}`);
    }
    return next();
  }, { prepend: true });

  // SessionStart-equivalent memory check, injected once per agent on the first model step.
  const sessionMemoryInjected = /* @__PURE__ */ new WeakSet();

  // UserPromptSubmit channel: inject matching reminders into the next model step.
  ctx.on("agent/pre-step", async ({ agent, messages, signal }, next) => {
    const decision = await next();
    if (decision.kind === "reject" || signal.aborted) return decision;
    const prompt = directPrompt(messages);
    if (!prompt) return decision;

    const injections = [];
    const summaries = [];
    // 上一次工具调用前累积的 pre-tool 提醒（PreToolUse 通道没有直接注入口，排队到这里）
    const pending = pendingPreNotes.drain(agent?.id);
    if (pending.text) {
      injections.push(pending.text);
      summaries.push("pre-tool");
    }
    if (config.sessionMemory && !sessionMemoryInjected.has(agent) && byFilename.has("session_memory_check.py")) {
      sessionMemoryInjected.add(agent);
      try {
        const started = await runOne("session_memory_check.py", { hook_event_name: "SessionStart" }, signal);
        if (started?.context) {
          injections.push(started.context);
          summaries.push("session-memory");
        }
      } catch (error) {
        recordHookFailure("session_memory_check.py", error);
        console.warn(`ai-agent-hub-reminders: session-memory failed: ${String(error)}`);
      }
    }

    const payload = {
      hook_event_name: "UserPromptSubmit",
      prompt,
      cwd: process.cwd(),
      _agent_source: "dsh",
      // 2026-12-22：让 hook 能识别当前会话是否用户手动创建的分身（taskline_upkeep_reminder.py 用）。
      session_id: String(agent?.id || ""),
    };
    const settled = await Promise.allSettled(
      scripts
        .filter(({ filename }) => filename !== "session_memory_check.py")
        .map(async ({ filename, script }) => {
          try {
            return { filename, context: hookContextText(await runHook(config, script, JSON.stringify(payload), signal)) };
          } catch (error) {
            recordHookFailure(filename, error);
            throw error;
          }
        }),
    );
    for (const result of settled) {
      if (result.status !== "fulfilled" || !result.value.context) continue;
      injections.push(result.value.context);
      summaries.push(result.value.filename.replace(/\.py$/i, ""));
    }
    // 失败告警：hook 静默失效时用户看不到任何信号，这里把它顶到会话里
    const failureNote = drainHookFailures();
    if (failureNote) {
      injections.push(failureNote);
      summaries.push("hook-failures");
    }
    if (injections.length === 0) return decision;
    return {
      kind: "enter",
      messages: [...decision.messages, noticeMessage(injections.join("\n\n"), summaries.join(", "))],
    };
  }, { prepend: true });
}
