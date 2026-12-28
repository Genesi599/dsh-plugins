/**
 * dsh-queue-triage — 队列分诊。
 *
 * 场景：用户往一个**正在跑**的会话里发消息时，不要让它干排 2 分钟队，而是立刻起一个
 * 「分诊分身」，由它读主线上下文后判定：纠偏/补充/紧急 → steer 进主线当前轮；
 * 独立新任务 → 分身自己做，做完交接再被归档。
 *
 * 2026-11-10 从 hub-desktop-ui 整块搬出（29 个函数 / 764 行，原 L1592-L2645 区间）。
 *
 * ## 为什么是工厂
 * 这批函数依赖两类必须**按引用共享**的东西：
 *
 * 1. `state` —— 分配在 hub-desktop-ui 的 `apply()` 里。`liveRunning` 由 hub 的
 *    `api-session/status` 处理器维护，`queueTriageRegistry` 等台账 hub 也在读写，
 *    复制一份立刻就不同步。
 * 2. `deps` —— 仍是 hub 的模块级 export（协议、消息拆解、扫盘、prompt 构造…）。
 *    分诊包反过来依赖它们，所以由调用方按值注入，而不是从 hub import（那会循环依赖）。
 *
 * ```js
 * const triage = createQueueTriage({ hub, ctx, state, deps });
 * const { spawnQueueTriage, handleHumanMessage, ... } = triage;
 * ```
 *
 * ## state（9 个）
 * defaultPreset / liveRunning(Map) / dispatchLedger(Map) / queueTriageEnabled /
 * queueTriageRegistry(Map) / queueTriageReminders(Map) / queueTriageArchiving(Set) /
 * queueTriageDone(Set) / triageSweepTimers(Map)
 *
 * 注：`inheritedContext` **不在** state 里 —— 实测它是 `spawnQueueTriage` 内部的
 * `let` 局部变量（原 L1686），随函数一起搬走即可。
 */
import { appendFileSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';

import { collectEvents, writeCloneHandoff } from 'dsh-clone-handoff';
import { shouldSteerCloneMessage } from './clone-delivery.js';
import {
  QUEUE_TRIAGE_TAG,
  isQueueTriageTitle,
  titleOf,
  projectOfSessionTitle,
  agentNameOfTitle,
  hostRoot,
  ensureLiveSession,
  ensureMemberAvatar,
  cleanCloneRegistry,
  readRegisteredSessionIds,
  readTaskFile,
  noticeMessage,
  pruneArchivedSessions,
  readJsonForWrite,
  writeJsonAtomic,
  guardRoutingFile,
  resumeInterruptedSessions,
  recordResumeSweep,
  dedupeActiveTitles,
  purgeOrphanCloneAvatars,
  readGlobalAvatars,
  readSessionEvents,
  compactSessionEvents,
  setTaskGoal,
  renderTasklinePrompt,
  planDelivery,
} from 'dsh-hub-core';

/** 包版本。 */
export const PACKAGE_VERSION = '0.1.2';

/** 本包承接的 29 个函数名。 */
export const TRIAGE_FUNCTIONS = ["isSessionRunning","lastEventRunning","pendingDispatchesOf","recordDispatch","queueTriageTitleFor","spawnQueueTriage","finalizeQueueTriage","notifyQueueTriageCaller","fallbackDeliverToTarget","memberStatusPanel","scanPendingUserMessages","routingWatermarkPath","readWatermark","writeWatermark","clearTriageSweep","scheduleTriageSweep","readTriageEvents","inspectTriageSession","finishTriage","recheckQueueTriage","triageLog","isRunningFast","sessionTitleById","pullFromQueueAndTriage","steerMainDirectly","pullFromQueueThenSteer","appendToInFlightTriage","handleHumanMessage","notifyCloneParent"];


/**
 * 造一套分诊函数。
 * @param {object} opts
 * @param {object} opts.hub   Cordis 上下文
 * @param {object} opts.ctx   同上（历史代码里 hub/ctx 混用）
 * @param {object} opts.state 9 个实例状态（见文件头）
 * @param {object} opts.deps  模块级工具函数（见 DEPS）
 */
export function createQueueTriage({ hub, ctx, state = {}, deps = {} }) {
  const {
    defaultPreset,
    liveRunning,
    dispatchLedger,
    queueTriageEnabled,
    queueTriageRegistry,
    queueTriageReminders,
    queueTriageArchiving,
    queueTriageDone,
    triageSweepTimers,
    // 2026-11-10（改点 4）：分诊分身专用的轻量 preset。空/缺省 = 跟主线同一个 defaultPreset。
    // 由 hub-desktop-ui 从 config.triagePreset 传进来。
    triagePresetOverride,
    // 2026-11-12 用户令「实际干活的分身 fork，分诊对话摘要吧」：分诊拿上下文的方式。
    // 'summary'（默认）= create + 厚摘要；'fork' = 继承真实完整历史（大会话很贵）。
    // 由 hub-desktop-ui 从 config.triageInherit 传进来。
    triageInheritMode,
  } = state;
  const {
    messagePartsOf,
    attachmentsRootOf,
    triageDecisionFromEvents,
    triageSteeredTo,
    titleOfSession,
    buildQueueTriagePrompt,
    summarizeInheritedContext,
  } = deps;

  const isSessionRunning = async (sessionId) => {
    const key = String(sessionId || '');
    if (!key) return undefined;
    try {
      const agents = ctx.get('agents');
      const agent = agents && typeof agents.get === 'function' ? agents.get(key) : undefined;
      if (agent && typeof agent.status === 'string' && agent.status) return agent.status === 'running';
    } catch (error) { /* ignore */ }
    if (liveRunning.has(key)) return liveRunning.get(key);
    try {
      const controller = ctx.get('sessionController');
      if (controller && typeof controller.list === 'function') {
        const value = await controller.list(new AbortController().signal);
        const rows = value && Array.isArray(value.items) ? value.items : (Array.isArray(value) ? value : []);
        const row = rows.find((item) => String(item && item.sessionId) === key);
        if (row) return Boolean(row.running);
      }
    } catch (error) { /* ignore */ }
    return undefined;
  };

  const lastEventRunning = (sessionId) => {
    const key = String(sessionId || '');
    return key && liveRunning.has(key) ? liveRunning.get(key) : undefined;
  };

  const pendingDispatchesOf = (sessionId) => {
    const entry = dispatchLedger.get(String(sessionId || ''));
    if (!entry) return 0;
    if (Date.now() - entry.lastAt > 30 * 60 * 1000) { dispatchLedger.delete(String(sessionId)); return 0; }
    return Math.max(0, Number(entry.pending) || 0);
  };

  const recordDispatch = (sessionId, running) => {
    const key = String(sessionId || '');
    if (!key) return;
    const entry = dispatchLedger.get(key) || { pending: 0, lastAt: Date.now() };
    if (running !== false) entry.pending += 1; // 空闲直达的不占排队位次
    entry.lastAt = Date.now();
    dispatchLedger.set(key, entry);
  };

  const queueTriageTitleFor = (project, baseRole) => {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    const stamp = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
    return `${project} · ${baseRole}｜${QUEUE_TRIAGE_TAG}-${stamp}`;
  };

  const spawnQueueTriage = async ({
    targetId, targetTitle, callerTitle, callerSessionId, text, images = [], imageBlocks = [],
    fromAgent = false, senderTitle = '',
  }) => {
    const project = projectOfSessionTitle(targetTitle);
    const memberName = agentNameOfTitle(targetTitle);
    const baseRole = memberName.includes('｜')
      ? memberName.slice(0, memberName.indexOf('｜')).trim() : memberName.trim();
    if (!project || !baseRole) {
      return { ok: false, error: '目标标题不是「<项目> · <成员>」格式，无法开分诊分身' };
    }
    const controller = ctx.get('sessionController');
    if (!controller || typeof controller.create !== 'function' || typeof controller.prompt !== 'function') {
      return { ok: false, error: 'sessionController 不可用' };
    }
    let sessionId = '';
    const title = queueTriageTitleFor(project, baseRole);
    // 2026-11-10（改点 4）：分诊分身默认跟主线用同一个 preset（`cordis`，deepseek-v4.1-flash +
    // reasoningEffort: max，实测单步 20–80 s，端到端 median 38 s / p90 141 s）。
    // 分诊只做「看一眼上下文 → 三选一 → 投递」，不需要重推理；配 `triagePreset` 换成
    // 轻量 preset / 低 reasoning，按单步耗时 1/2~1/3 估算能把 median 压到 ~15 s 量级。
    // ⚠️ 这会改变判定质量，建议配合「对象级判据」一起评估，别单独上。
    const triagePreset = String(triagePresetOverride || '') || defaultPreset;
    /**
     * 分诊怎么拿上下文（2026-11-12 用户令：「实际干活的分身 fork，分诊对话摘要吧，
     * 摘要可以多一点，准确一点」）。
     *
     * 分诊只做「看一眼 → A/B/C 三选一 → 投递」，不需要全史；而 fork 一份全史要复制
     * 27 MB 磁盘、开局输入被推到近 1M 窗口（实测本体会话 inputTokens 峰值 844,030 / 1M），
     * 性价比极低。所以默认走 **create + 厚摘要**，fork 保留为可选项。
     *
     *   'summary'（默认）：新建空会话 + summarizeInheritedContext（24 轮 / 单条 2000 字 / 总量 24k）
     *   'fork'          ：controller.fork 继承真实完整历史（大会话会很贵，慎用）
     */
    const triageInherit = String(triageInheritMode || 'summary').toLowerCase();
    let usedFork = false;
    if (triageInherit === 'fork' && typeof controller.fork === 'function') {
      try {
        const forked = await controller.fork({ sessionId: String(targetId) });
        sessionId = String((forked && forked.sessionId) || '');
        if (sessionId) usedFork = true;
      } catch (error) {
        try {
          console.warn(`[hub-queue-triage] fork failed, fallback to create: ${String((error && error.message) || error)}`);
        } catch { /* ignore */ }
      }
    }
    if (sessionId) {
      // 2026-11-12（同 hub-agent-tasks 的防护）：fork 会继承父标题，改名失败就会留一条
      // 与本体同名的孤儿。这里同样兜底——先试「｜未命名fork-<短id>」，再失败就归档。
      try {
        await controller.rename({ sessionId, title });
      } catch (renameError) {
        let salvaged = false;
        try {
          await controller.rename({ sessionId, title: `${title}｜未命名fork-${String(sessionId).slice(-6)}` });
          salvaged = true;
        } catch { /* 兜底也失败 → 归档 */ }
        if (!salvaged) {
          try {
            const registry = ctx.get('workspaceRegistry');
            if (registry && typeof registry.archiveSession === 'function') {
              await registry.archiveSession(sessionId, { stopActivity: true });
            }
          } catch { /* ignore */ }
          return { ok: false, error: `分诊会话改名失败且已归档：${String((renameError && renameError.message) || renameError)}` };
        }
      }
      try { ensureMemberAvatar(project, agentNameOfTitle(title), hostRoot(ctx)); } catch (error) { /* 头像失败不挡 */ }
    } else {
      try {
        const created = await controller.create({ cwd: hostRoot(ctx), agentPreset: triagePreset });
        sessionId = String((created && created.sessionId) || '');
        if (!sessionId) return { ok: false, error: '创建分诊会话未返回 sessionId' };
        try { await controller.rename({ sessionId, title }); } catch (error) { /* 改名失败不挡分诊 */ }
        try { ensureMemberAvatar(project, agentNameOfTitle(title), hostRoot(ctx)); } catch (error) { /* 头像失败不挡 */ }
      } catch (error) {
        return { ok: false, error: `创建分诊会话失败：${String((error && error.message) || error)}` };
      }
    }
    // 继承本体上下文（2026-11-09 用户判据：分身必须共享本体上下文，否则不该叫分身）：
    // fork 成功时分身已持有真实完整历史，再拼摘要就是重复注入，跳过；
    // 走 create 时必须靠摘要补上下文——用量见 summarizeInheritedContext 的默认参数。
    let inheritedContext = '';
    if (!usedFork) {
      try {
        const pool = await readSessionEvents(ctx, String(targetId));
        const compact = compactSessionEvents(pool && pool.events ? pool.events : []);
        inheritedContext = summarizeInheritedContext(
          compact && compact.events ? compact.events : [],
          { attachmentsRoot: attachmentsRootOf() },
        );
      } catch (error) {
        try { console.warn(`[hub-desktop-ui] triage inherit context failed: ${String(error && error.message || error)}`); } catch { /* ignore */ }
      }
    }
    const entry = {
      targetId: String(targetId),
      targetTitle: String(targetTitle),
      callerTitle: String(callerTitle || ''),
      callerSessionId: String(callerSessionId || ''),
      originalText: String(text || ''),
      inheritedContext,
      // 2026-11-09「分诊没转述图片」：hasImage 以**这条消息自己带的图**为准（以前靠摘要里
      // 找「张图片」判，而摘要里根本没有用户轮次 → 恒 false）。继承上下文里出现过图片路径也算。
      images: Array.isArray(images) ? images : [],
      hasImage: (Array.isArray(images) && images.length > 0)
        || /张图片/.test(String(inheritedContext || '')),
      messageCount: 1,
      // 2026-11-11（用户令）：跨 agent 的 agent_message 也进分诊。`fromAgent` 让任务书
      // 用它区分「用户原话」与「别的 agent 发来的话」（A 类必须把要点原样带给主线，
      // 因为主线拿不到原文；C 类直接静默，不再往发信方塞一条结论造成双消息）。
      fromAgent: Boolean(fromAgent),
      senderTitle: String(senderTitle || ''),
      project, baseRole, title, createdAt: Date.now(),
    };
    queueTriageRegistry.set(sessionId, entry);
    // 图片原样随任务书下发给分诊分身（content 里带 image 附件块）：它自己的模型是多模态的，
    // 直接看图比「读路径再 read_image」少一跳。附件块投递失败时退回纯文本任务书（路径兜底）。
    const dispatch = async (withImages) => {
      const content = [{ type: 'text', text: buildQueueTriagePrompt(entry) }];
      if (withImages) content.push(...imageBlocks);
      return controller.prompt({
        requestId: `hub-triage-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        sessionId,
        mode: 'queue',
        content,
      }, new AbortController().signal);
    };
    try {
      try {
        await dispatch(imageBlocks.length > 0);
      } catch (error) {
        if (imageBlocks.length === 0) throw error;
        // 附件块被拒（不同 Host 版本 content 校验不一致）→ 退回文字 + 本地路径
        console.warn(`[hub-desktop-ui] triage image blocks rejected, fallback to paths: ${String((error && error.message) || error)}`);
        await dispatch(false);
      }
    } catch (error) {
      queueTriageRegistry.delete(sessionId);
      try {
        const registry = ctx.get('workspaceRegistry');
        if (registry && typeof registry.archiveSession === 'function') {
          await registry.archiveSession(sessionId, { stopActivity: true });
        }
      } catch (cleanupError) { /* 清不掉也不挡退化为排队 */ }
      return { ok: false, error: `分诊分身投递失败：${String((error && error.message) || error)}` };
    }
    return { ok: true, sessionId, title };
  };

  const finalizeQueueTriage = async (sessionId, { reason = 'handoff', decision = '', attempt = 1 } = {}) => {
    const key = String(sessionId);
    if (queueTriageArchiving.has(key)) return { ok: false, error: '已在归档中' };
    queueTriageArchiving.add(key);
    // 被外部 agent_message 唤醒、又开始新一轮的分身不要归档（会和这一轮打架）。
    // ⚠️ 2026-11-11 修（用户报「这个分诊怎么没有自动回收」）：旧实现这里**直接 return**，
    // 注释写「等下一次 turn-stopping 再收」—— 但一次性分诊分身跑完就**不会再有下一次 turn** 了，
    // 于是这条分身永远留在侧栏。
    // 实证：session-2770b409（应用开发 · Cashew Local工程师｜queue分诊-101747）10:17:47 建，
    // 10:18:01 已给出【分诊结论】A、事件以 turn/end 收尾，之后 13 分钟仍未归档；
    // 而 `finishTriage` 在设 3s 定时器前就 `clearTriageSweep(key)` 了，所以也没有别的重试兜底。
    // 改法：自带退避重试（20s × 6 次 ≈ 2 分钟），到上限才放弃并留一条可检索的警告。
    try {
      if ((await isSessionRunning(key)) === true) {
        queueTriageArchiving.delete(key);
        if (attempt <= 6) {
          const timer = setTimeout(() => {
            finalizeQueueTriage(key, { reason, decision, attempt: attempt + 1 }).catch(() => {});
          }, 20000);
          if (typeof timer.unref === 'function') timer.unref();
          return { ok: false, error: `会话仍在运行，20s 后重试归档（第 ${attempt} 次）` };
        }
        console.warn(`[hub-desktop-ui] queue triage 已重试 ${attempt - 1} 次仍显示运行中，放弃归档: ${key}`);
        return { ok: false, error: '会话仍在运行，已达重试上限（6 次 × 20s）' };
      }
    } catch (error) { /* 状态查不到就照常归档 */ }
    const entry = queueTriageRegistry.get(key) || {};
    let handoff = null;
    let events = [];
    try {
      const liveSvc = ctx.get('sessions');
      const session = liveSvc && typeof liveSvc.get === 'function' ? liveSvc.get(key) : undefined;
      try { events = await collectEvents(ctx, session, key); } catch (error) { events = []; }
      const title = String(entry.title || '');
      const registry = ctx.get('workspaceRegistry');
      if (registry && typeof registry.archiveSession === 'function') {
        await registry.archiveSession(key, { stopActivity: true });
      }
      const project = projectOfSessionTitle(title);
      const memberName = agentNameOfTitle(title);
      if (project && memberName.includes('｜')) {
        try { cleanCloneRegistry(project, memberName, hostRoot(ctx)); } catch (error) { /* ignore */ }
        try {
          handoff = writeCloneHandoff(project, memberName, key, title, events, hostRoot(ctx));
        } catch (error) {
          handoff = { ok: false, error: String((error && error.message) || error) };
        }
      }
      try { await pruneArchivedSessions(ctx); } catch (error) { /* ignore */ }
    } catch (error) {
      queueTriageArchiving.delete(key);
      console.warn(`[hub-desktop-ui] queue triage archive failed: ${String(error)}`);
      return { ok: false, error: String((error && error.message) || error) };
    }
    queueTriageArchiving.delete(key);
    queueTriageRegistry.delete(key);
    queueTriageReminders.delete(key);
    queueTriageDone.add(key);
    if (queueTriageDone.size > 500) queueTriageDone.clear(); // 防无限增长
    console.log(`[hub-desktop-ui] queue triage archived (${reason}${decision ? `/${decision}` : ''}): ${key}`);
    return { ok: true, handoff };
  };

  const notifyQueueTriageCaller = async (entry, text) => {
    const sid = String(entry.callerSessionId || '');
    if (!sid) return false;
    const controller = ctx.get('sessionController');
    if (!controller || typeof controller.prompt !== 'function') return false;
    try {
      const live = await ensureLiveSession(ctx, controller, sid);
      if (!live || !live.ok) return false;
        const callerRunning = await isSessionRunning(String(live.session.id));
      await controller.prompt({
        requestId: `hub-triage-report-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        sessionId: String(live.session.id),
        // 用户令「不允许排队」（2026-11-09）：派活方在跑就 steer 插进它的当前轮，空闲才 queue 起一轮
        mode: callerRunning === false ? 'queue' : 'steer',
        content: [{ type: 'text', text }],
      }, new AbortController().signal);
      return true;
    } catch (error) {
      console.warn(`[hub-desktop-ui] queue triage notify caller failed: ${String(error)}`);
      return false;
    }
  };

  const fallbackDeliverToTarget = async (entry) => {
    const controller = ctx.get('sessionController');
    if (!controller || typeof controller.prompt !== 'function') return false;
    try {
      const live = await ensureLiveSession(ctx, controller, String(entry.targetId));
      if (!live || !live.ok) return false;
      const running = await isSessionRunning(String(entry.targetId));
      await controller.prompt({
        requestId: `hub-triage-fallback-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        sessionId: String(live.session.id),
        mode: running === false ? 'queue' : 'steer',
        content: [{ type: 'text', text: String(entry.originalText || '') }],
      }, new AbortController().signal);
      return true;
    } catch (error) {
      console.warn(`[hub-desktop-ui] queue triage fallback failed: ${String(error)}`);
      return false;
    }
  };

  const memberStatusPanel = async (project) => {
    const root = hostRoot(ctx);
    const row = readTaskFile(project, root);
    // ⚠️ readTaskFile 的 `tasks` 字段是**整个 JSON 对象**（{tasks:[...], avatars, memberSessions}），
    // 不是数组——2026-10-26 Yat2 验收「面板未命中」的真因就是按数组取导致恒空。
    const raw = row && row.tasks && typeof row.tasks === 'object' && !Array.isArray(row.tasks) ? row.tasks : {};
    const tasks = Array.isArray(raw.tasks) ? raw.tasks : (Array.isArray(raw) ? raw : []);
    const memberSessions = raw.memberSessions && typeof raw.memberSessions === 'object' ? raw.memberSessions : {};
    const memberNames = new Set(Object.keys(memberSessions));
    for (const task of tasks) {
      for (const name of (Array.isArray(task && task.members) ? task.members : [])) memberNames.add(String(name));
    }

    // 标题映射：sessions.list() 的活会话 → sessionTitle（同一 hub 服务，注意与 tools 作用域里的同名 helper 区分）
    const titleById = new Map();
    try {
      const sessionsSvc = ctx.get('sessions');
      const live = sessionsSvc && typeof sessionsSvc.list === 'function' ? sessionsSvc.list() : [];
      const titles = ctx.get('sessionTitle');
      for (const session of (Array.isArray(live) ? live : [])) {
        const id = String((session && session.id) || '');
        if (!id) continue;
        let title = '';
        try {
          const snap = titles && typeof titles.get === 'function' ? titles.get(session) : undefined;
          title = String((snap && snap.title) || '');
        } catch (error) { /* ignore */ }
        if (title) titleById.set(id, title);
      }
    } catch (error) { /* ignore */ }

    // 归档集合先取（后面所有分支共用）。
    // 2026-12-12 修「面板显示归档分身」：tasks.json 的 task.sessionIds 可能记着**已归档的旧壳/分身**
    // （实测「DSH工程师」被 t3 那条线记成归档分身 session-fca67c7e…，面板显示 8b0bbcb1，
    // 而真实成员线是新壳 97a8adcc）。旧代码只对「标题前缀反查」分支做了归档过滤，
    // task.sessionIds / memberSessions 两个分支完全没过滤；叠加 Set 插入顺序（task 先入）
    // 和 shown 去重（同名只留第一条），归档分身就把真成员行挤掉了。
    let archivedSessionIds = null;
    try {
      const reg = ctx.get('workspaceRegistry');
      archivedSessionIds = reg && Array.isArray(reg.archivedSessionIds)
        ? new Set(reg.archivedSessionIds.map(String)) : null;
    } catch (error) { archivedSessionIds = null; }
    const isArchivedId = (id) => Boolean(archivedSessionIds && archivedSessionIds.has(String(id)));

    // 目标会话集合：memberSessions 精确映射（优先）+ tasks.sessionIds + 标题前缀反查
    const sessionIds = new Set();
    // 2026-10-27 反查兜底：新建/还没跑过首轮的会话 sessionTitle 投影为空 → 面板名字退化成
    // id 尾号（实测「Cashew Local工程师」显示成 bc276fbc）。从 tasks.json 建 sessionId → 成员名
    // 反查表：memberSessions 反转 + 「单成员任务的 sessionIds」明确归属（多成员歧义不映射）。
    const nameBySessionId = new Map();
    for (const [name, rawIds] of Object.entries(memberSessions)) {
      for (const id of (Array.isArray(rawIds) ? rawIds : (rawIds ? [rawIds] : []))) {
        nameBySessionId.set(String(id), String(name));
      }
    }
    // 先入 memberSessions（权威映射），再入 task.sessionIds；两边都跳过归档 id。
    for (const rawIds of Object.values(memberSessions)) {
      for (const id of (Array.isArray(rawIds) ? rawIds : (rawIds ? [rawIds] : []))) {
        const key = String(id);
        if (!isArchivedId(key)) sessionIds.add(key);
      }
    }
    for (const task of tasks) {
      const members = Array.isArray(task && task.members) ? task.members.map(String) : [];
      const ids = Array.isArray(task && task.sessionIds) ? task.sessionIds.map(String) : [];
      if (members.length === 1 && ids.length >= 1) {
        for (const id of ids) if (!nameBySessionId.has(id)) nameBySessionId.set(id, members[0]);
      }
      for (const id of ids) if (!isArchivedId(id)) sessionIds.add(id);
    }
    const runningById = new Map();
    try {
      const controller = ctx.get('sessionController');
      if (controller && typeof controller.list === 'function') {
        const value = await controller.list(new AbortController().signal);
        const listed = value && Array.isArray(value.items) ? value.items : (Array.isArray(value) ? value : []);
        // 2026-10-29：过滤已归档会话——归档的仍留在 controller.list/byId（如刚回收的测试
        // 分身），不过滤会在面板显示成🟢空闲的"幽灵成员"（Yat2 实测报残留）。
        // 2026-12-12：归档集合改在函数上部统一取（archivedSessionIds），此处复用。
        const archivedIds = archivedSessionIds;
        for (const item of listed) {
          const id = String((item && item.sessionId) || '');
          if (!id) continue;
          runningById.set(id, Boolean(item && item.running));
          const title = titleById.get(id) || '';
          if (title.startsWith(`${project} · `) && !(archivedIds && archivedIds.has(id))) sessionIds.add(id);
        }
      }
    } catch (error) { /* 列表不可用就只用精确映射 */ }

    const lines = [];
    const shown = new Set();
    for (const id of sessionIds) {
      const running = runningById.has(id) ? runningById.get(id) : await isSessionRunning(id);
      if (running === undefined) continue;
      const pending = pendingDispatchesOf(id);
      const title = titleById.get(id) || '';
      // 取名优先级：会话标题（含「项目 · 」前缀的剥掉）→ tasks.json 反查成员名 → id 尾号
      const name = title.startsWith(`${project} · `)
        ? title.slice(project.length + 3)
        : (title || nameBySessionId.get(id) || id.slice(-8));
      if (shown.has(name)) continue;
      shown.add(name);
      lines.push(`- ${name}：${running ? '🔴 运行中' : '🟢 空闲'}`
        + (pending > 0 ? `（本进程运行中已派发 ${pending} 条）` : '')
        + ` · ${id.slice(-8)}`);
      if (lines.length >= 30) break;
    }
    if (lines.length === 0 && memberNames.size > 0) {
      for (const name of [...memberNames].slice(0, 15)) lines.push(`- ${name}：无绑定会话可判定（可 taskline_list 查）`);
    }
    return lines.join('\n');
  };

  const scanPendingUserMessages = (events, routing, watermark) => {
    const pending = [];
    let maxId = 0;
    let skippedHistorical = 0;
    for (const event of Array.isArray(events) ? events : []) {
      if (!event || event.type !== 'user/message') continue;
      const data = event.data || {};
      const message = data.message || data;
      if (!message || message.role !== 'user') continue;
      const source = message.source || {};
      if (source.kind && source.kind !== 'user') continue;
      const id = event.id !== undefined ? event.id : (event.key !== undefined ? event.key : event.seq);
      if (id === undefined || id === null) continue;
      const numeric = Number(id);
      if (Number.isFinite(numeric) && numeric > maxId) maxId = numeric;
      if (routing && routing[String(id)]) continue;
      // 首次运行（无水位）：历史一律不算待归线（只用来定水位），只统计跳过了多少条
      if (watermark === null) {
        skippedHistorical += 1;
        continue;
      }
      if (Number.isFinite(numeric) && numeric <= watermark) {
        skippedHistorical += 1;
        continue;
      }
      pending.push(String(id));
    }
    return { pending, maxId, skippedHistorical };
  };

  const routingWatermarkPath = (project) => join(
    hostRoot(ctx), '.hub', 'projects', String(project).replace(/[\\/:*?"<>|]/g, '_'), '.routing-watermark',
  );

  const readWatermark = (project) => {
    try {
      const raw = readFileSync(routingWatermarkPath(project), 'utf8').trim();
      const n = Number(raw);
      return Number.isFinite(n) && n > 0 ? n : null;
    } catch { return null; }
  };

  const writeWatermark = (project, value) => {
    try {
      const file = routingWatermarkPath(project);
      mkdirSync(dirname(file), { recursive: true });
      writeFileSync(file, String(value), 'utf8');
      return true;
    } catch (error) {
      // 写水位失败不能阻断回合结束，只告警
      console.warn(`[hub-desktop-ui] watermark write failed: ${String(error)}`);
      return false;
    }
  };

  const clearTriageSweep = (key) => {
    const timer = triageSweepTimers.get(key);
    if (timer) {
      try { clearTimeout(timer); } catch (error) { /* ignore */ }
      triageSweepTimers.delete(key);
    }
  };

  const scheduleTriageSweep = (key, delayMs, attempt) => {
    clearTriageSweep(key);
    const timer = setTimeout(() => {
      triageSweepTimers.delete(key);
      recheckQueueTriage(key, attempt).catch(() => {});
    }, Math.max(1000, delayMs));
    if (timer && typeof timer.unref === 'function') timer.unref();
    triageSweepTimers.set(key, timer);
  };

  const readTriageEvents = async (sessionId) => {
    const id = String(sessionId || '');
    if (!id) return [];
    const pools = [];
    try {
      const pool = await readSessionEvents(ctx, id);
      if (pool && Array.isArray(pool.events) && pool.events.length) pools.push(pool.events);
    } catch (error) { /* ignore */ }
    try {
      const controller = ctx.get('sessionController');
      if (controller && typeof controller.inspect === 'function') {
        const info = await controller.inspect(id);
        for (const candidate of [
          info && info.events, info && info.entries, info && info.prefix,
          info && info.record && info.record.events,
        ]) {
          if (Array.isArray(candidate) && candidate.length) { pools.push(candidate); break; }
        }
      }
    } catch (error) { /* 冷会话/读不到就只看投影 */ }
    const seen = new Set();
    const merged = [];
    for (const pool of pools) {
      for (const event of pool) {
        if (!event) continue;
        const idKey = `${event.type}#${event.seq}#${event.time}`;
        if (seen.has(idKey)) continue;
        seen.add(idKey);
        merged.push(event);
      }
    }
    merged.sort((a, b) => (Number(a.seq) || 0) - (Number(b.seq) || 0));
    return merged;
  };

  const inspectTriageSession = async (entry, key) => {
    const own = await readTriageEvents(key);
    const target = await readTriageEvents(String(entry.targetId || ''));
    const caller = entry.callerSessionId ? await readTriageEvents(String(entry.callerSessionId)) : [];
    const since = Number(entry.createdAt) || 0;
    const withinWindow = (pool) => (since
      ? pool.filter((event) => !Number(event.time) || Number(event.time) >= since)
      : pool);
    const decision = triageDecisionFromEvents(own)
      || triageDecisionFromEvents(withinWindow(target), since)
      || triageDecisionFromEvents(withinWindow(caller), since);
    const steered = triageSteeredTo(own, entry.targetId)
      || triageSteeredTo(withinWindow(target), entry.targetId);
    const worked = own.some((event) => event && event.type === 'tool/call')
      || target.some((event) => event && event.type === 'tool/call' && Number(event.time) >= since);
    return { decision, steered, worked, ownCount: own.length };
  };

  const finishTriage = (key, { reason = 'handoff', decision = '' } = {}) => {
    clearTriageSweep(key);
    setTimeout(() => { finalizeQueueTriage(key, { reason, decision }).catch(() => {}); }, 3000);
  };

  const recheckQueueTriage = async (key, attempt = 1, fromAgent) => {
    const entry = queueTriageRegistry.get(key);
    if (!entry || queueTriageArchiving.has(key) || queueTriageDone.has(key)) return;
    const state = await inspectTriageSession(entry, key);
    if (state.decision || state.steered) {
      const decision = state.decision || '';
      if (decision) entry.decision = decision;
      finishTriage(key, { reason: decision ? 'handoff' : 'steer-only', decision });
      // 2026-11-10 用户报「还是给本体发了两条消息」——根因在这里：
      // 分诊分身**自己已经 agent_message 报过**「【分诊结论】C —— …」，
      // 插件再发一条「【分诊 · 已闭环 …】结论 C」就是同一件事说两遍。
      // 只有 B 需要这条通知：它在**新建的线**里干活，本体否则完全不知道消息去哪了。
      // A 更不用发（结论已随 steer 正文进主线，任务书里明确要求分身别补发）。
      if (decision === 'B') {
        notifyQueueTriageCaller(entry,
          '【分诊 · 已分流 · 分身已自动回收】\n'
          + `「${entry.targetTitle}」在运行，这条消息已判为独立任务，由分诊分身新建线承接（结论 ${decision}）。`,
        ).catch(() => {});
      }
      return;
    }
    // 本回合结束时催一次（最多 2 次），但不靠它做判定
    if (attempt === 1) {
      const count = (queueTriageReminders.get(key) || 0) + 1;
      queueTriageReminders.set(key, count);
      if (count <= 2 && fromAgent && fromAgent.inbox && typeof fromAgent.inbox.append === 'function') {
        fromAgent.inbox.append('next-step', noticeMessage(
          '【分诊没做完 · 别停】你是 queue 分诊分身，本回合还没看到明确结论。\n'
          + `现在立刻二选一：① \`taskline_prompt {session: "${entry.targetId}", mode: "steer", text: "..."}\` 把消息插进主线当前轮；`
          + '② 自己在这条分身里做完。\n'
          + `然后 \`agent_message\` 给「${entry.callerTitle || entry.targetTitle}」发一行【分诊结论】A/B 交接（别用 send_message）。`
          + '（插件会在你交接后自动回收；不许就这么停着）',
          'triage-guard',
        ));
      }
    }
    if (attempt < 4) {
      scheduleTriageSweep(key, attempt === 1 ? 8000 : attempt === 2 ? 20000 : 40000, attempt + 1);
      return;
    }
    // 终判：重扫用尽仍无结论
    if (!state.worked) {
      const delivered = await fallbackDeliverToTarget(entry);
      notifyQueueTriageCaller(entry,
        `【分诊 · 兜底回收】分诊分身「${entry.title}」多轮重扫都没给出结论，`
        + `已把原消息直接送进「${entry.targetTitle}」${delivered ? '' : '（⚠️ 投递也失败，请手工转投）'}；分身已自动回收。`,
      ).catch(() => {});
    } else {
      notifyQueueTriageCaller(entry,
        `【分诊 · 已回收但没交接】分诊分身「${entry.title}」动过工具却没给【分诊结论】就停了，`
        + '已自动归档（全部 assistant 输出落在 `.hub/projects/<项目>/clone-handoffs/`），'
        + `原消息未重复投递——如需它继续，请重新对「${entry.targetTitle}」派一次。`,
      ).catch(() => {});
    }
    finishTriage(key, { reason: 'fallback' });
  };

  const triageLog = (line) => {
    try {
      const dir = join(hostRoot(ctx), '.hub', 'tmp');
      mkdirSync(dir, { recursive: true });
      const file = join(dir, 'queue-triage.log');
      try {
        const stat = statSync(file);
        if (stat.size > 512 * 1024) rmSync(file, { force: true });
      } catch (error) { /* 不存在就算了 */ }
      appendFileSync(file, `[${new Date().toISOString()}] ${line}\n`, 'utf8');
    } catch (error) { /* 日志失败绝不影响主流程 */ }
  };

  const isRunningFast = (sessionId) => {
    const key = String(sessionId || '');
    if (!key) return false;
    try {
      const agents = ctx.get('agents');
      const agent = agents && typeof agents.get === 'function' ? agents.get(key) : undefined;
      if (agent && typeof agent.status === 'string') return String(agent.status) === 'running';
    } catch (error) { /* 继续用快照 */ }
    return liveRunning.has(key) ? Boolean(liveRunning.get(key)) : false;
  };

  const sessionTitleById = (sessionId) => {
    try {
      const sessions = ctx.get('sessions');
      const session = sessions && typeof sessions.get === 'function' ? sessions.get(String(sessionId)) : undefined;
      if (!session) return '';
      const titles = ctx.get('sessionTitle');
      const snap = titles && typeof titles.get === 'function' ? titles.get(session) : undefined;
      return String((snap && snap.title) || '');
    } catch (error) { return ''; }
  };

  // ── 2026-11-11（用户令）：跨 agent 的 agent_message 也要立即分诊 ─────────────
  // 现场证据（`.hub/tmp/queue-triage.log`）：07:53:37「应用开发 · DSH sync工程师」发来的
  // agent_message 落到已在跑的主线时，被旧守卫 `text.startsWith('【来自')` 一刀切
  // `SKIP(self-steer)` —— 也就是说**所有** agent 消息都没进分诊，直接插进主线当前轮。
  // 而成员协议要求「运行中收到别的 agent 消息不打断主线」，这条守卫等于把协议废掉。
  //
  // 新口径：看**发送方**，只有分诊线自己的分身才算回环（它投的文本标题里带 `queue分诊`）：
  //   · `【来自 <项目> · <成员>｜queue分诊-123456】…` → 分诊线自己 → 硬跳过（否则套娃）
  //   · `【来自 <项目> · <成员>】…`（普通 agent_message）→ 正常走 A/B/C
  // 信源识别两条腿：`rpcId` 前缀 `agent-msg-`（hub-agent-tasks/index.js:203 的 requestId 原样
  // 回显成 source.rpcId）或正文以「【来自 」开头（其它 agent 通道也这么写）。
  const AGENT_MSG_RPC = /^agent-msg-/;
  const FROM_PREFIX = /^【来自\s*([^】]*)】/;
  /** 发送方标题是不是「分诊线自己的分身」（标题带 queue分诊 / 在途分诊台账里）。 */
  const isTriageSenderTitle = (senderTitle) => {
    const s = String(senderTitle || '').trim();
    if (!s) return false;
    if (s.includes(QUEUE_TRIAGE_TAG) || /queue分诊/.test(s)) return true;
    for (const entry of queueTriageRegistry.values()) {
      if (entry && String(entry.title || '') === s) return true;
    }
    return false;
  };

  // 同一条消息会来两次（`agent/inbox/inserted` 一次 + `session/event` 的 user/message 一次，
  // 实测相隔 ~2 s）。分诊分身一旦被起，第二次若再进 appendToInFlightTriage，**同一条消息会被
  // 判两遍 → 主体收到两条**（2026-11-09 用户报过「分诊为啥要给本体发两条消息」）。
  // 用 messageId 去重：判定真正落地后 10 分钟内不再处理同一条。
  const recentTriaged = new Map();
  const TRIAGE_DEDUPE_MS = 10 * 60 * 1000;
  const markTriaged = (messageId) => {
    if (!messageId) return;
    const now = Date.now();
    for (const [key, at] of recentTriaged) {
      if (now - at > TRIAGE_DEDUPE_MS) recentTriaged.delete(key);
    }
    recentTriaged.set(String(messageId), now);
  };
  const unmarkTriaged = (messageId) => { if (messageId) recentTriaged.delete(String(messageId)); };
  const alreadyTriaged = (messageId) => Boolean(messageId) && recentTriaged.has(String(messageId));

  const pullFromQueueAndTriage = async (sessionId, messageId, text, title, images = [], imageBlocks = [], meta = {}) => {
    const fromAgent = Boolean(meta && meta.fromAgent);
    const senderTitle = String((meta && meta.senderTitle) || '');
    const controller = ctx.get('sessionController');
    if (!controller || typeof controller.updateQueue !== 'function') {
      triageLog(`NO-UPDATEQUEUE session=${sessionId}`);
      return false;
    }
    try {
      // 先看一眼队列投影里的 id，便于和 inbox 的 message id 对照（下次失败一眼看出是 id 不匹配还是别的）
      let queueKnown = false;
      try {
        if (typeof controller.state === 'function') {
          const st = await controller.state({ sessionId });
          if (st && Array.isArray(st.queue)) {
            queueKnown = true;
            const queue = st.queue;
            triageLog(`QUEUE session=${sessionId} our=${messageId} items=${queue.map((item) => `${String(item && item.id)}:${String(item && item.placement)}`).join(',') || '(empty)'}`);
            if (!queue.some((item) => String(item && item.id) === String(messageId))) {
              triageLog(`SKIP(not-queued) session=${sessionId} id=${messageId}`);
              return false;
            }
          }
        }
      } catch (error) { /* 读不到就照旧尝试摘 */ }
      await controller.updateQueue({ sessionId, itemId: messageId, action: { kind: 'remove' } });
      triageLog(`REMOVE-OK session=${sessionId} id=${messageId}`);
      // 2026-11-10：这里曾加过一条「【分诊】已接管这条消息…」的进度提示，
      // 用户看到后明确否决（「这个你发到本体干嘛？」）——分诊本身是透明的中间过程，
      // 往主线塞提示反而多一条噪声。已撤除，不要再加回来。
      // 要看分诊有没有在跑：`.hub/tmp/queue-triage.log` 的 REMOVE-OK → SPAWN-OK 两行。
    } catch (error) {
      // 常见原因：消息已被 claim 进当前 step（那就已经不算"排队"了）或 item 不在队列里
      const failMsg = String((error && error.message) || error);
      // 已 claim → 消息已经进主线（分诊来不及）；不在队列 → id 对不上或已被别的路径摘走
      const failKind = /no longer pending|already/i.test(failMsg) ? 'already-claimed' : 'not-queued-or-error';
      triageLog(`REMOVE-FAIL(${failKind}) session=${sessionId} id=${messageId} err=${failMsg}`);
      return false;
    }
    const spawned = await spawnQueueTriage({
      targetId: sessionId,
      targetTitle: title,
      // 2026-11-11：agent 来源时「派活方」是发信的那个 agent（不是主线自己）——
      // B 类交接义务要往它回，A 类正文也不再额外 @@ 主线。
      callerTitle: fromAgent ? (senderTitle || title) : title,
      callerSessionId: fromAgent ? '' : sessionId,
      text,
      images,
      imageBlocks,
      fromAgent,
      senderTitle,
    });
    if (spawned && spawned.ok) {
      markTriaged(messageId);
      triageLog(`SPAWN-OK session=${sessionId} triage=${spawned.sessionId} images=${(images || []).length} fromAgent=${fromAgent}${senderTitle ? ` sender=${senderTitle}` : ''}`);
      return true;
    }
    triageLog(`SPAWN-FAIL session=${sessionId} err=${String(spawned && spawned.error)}`);
    // 2026-11-10 修「消息可能丢失」：上面 REMOVE-OK 已经把这条从原生队列摘掉了，
    // 这里 spawn 失败若还 return false，上层会以为「没处理、让原生投」——但队列里已经没它了，
    // 这条消息就永久丢了。APPEND-FAIL 分支早就做了同款兜底（triage-append-fallback），
    // spawn 路径漏了，补上：直接 steer 进主线当前轮。
    const steeredAfterSpawnFail = await steerMainDirectly({
      sessionId, text, images, imageBlocks, reason: 'triage-spawn-fallback',
    });
    triageLog(`SPAWN-FAIL-${steeredAfterSpawnFail ? 'STEER-OK' : 'STEER-FAIL'} session=${sessionId}`);
    return steeredAfterSpawnFail;
  };

  const steerMainDirectly = async ({ sessionId, text, images = [], imageBlocks = [], reason = '' }) => {
    const controller = ctx.get('sessionController');
    if (!controller || typeof controller.prompt !== 'function') {
      triageLog(`STEER-MAIN-NO-CONTROLLER session=${sessionId} reason=${reason}`);
      return false;
    }
    const paths = (images || []).filter((img) => img && img.path).map((img) => `- ${img.path}`);
    try {
      await controller.prompt({
        requestId: `hub-late-steer-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        sessionId: String(sessionId),
        mode: 'steer',
        content: [{
          type: 'text',
          text: `【用户追加消息（本来会排队，已直接插进当前轮）】\n${String(text || '（这条只有图片，没有文字）')}`
            + (paths.length ? `\n\n附带图片（需要时 read_image）：\n${paths.join('\n')}` : ''),
        }, ...(imageBlocks || [])],
      }, new AbortController().signal);
      triageLog(`STEER-MAIN-OK session=${sessionId} reason=${reason}`);
      return true;
    } catch (error) {
      triageLog(`STEER-MAIN-FAIL session=${sessionId} reason=${reason} err=${String((error && error.message) || error)}`);
      return false;
    }
  };

  const pullFromQueueThenSteer = async (sessionId, messageId, text, title, images = [], imageBlocks = []) => {
    const controller = ctx.get('sessionController');
    try {
      if (controller && typeof controller.updateQueue === 'function') {
        await controller.updateQueue({ sessionId, itemId: messageId, action: { kind: 'remove' } });
        triageLog(`STEER-REMOVE-OK session=${sessionId} id=${messageId}`);
      }
    } catch (error) {
      // 已被 claim 进当前 step / 不在队列 → 交给原生路径，不重复投
      triageLog(`STEER-REMOVE-FAIL session=${sessionId} id=${messageId} err=${String((error && error.message) || error)}`);
      return false;
    }
    return steerMainDirectly({ sessionId, text, images, imageBlocks, reason: `direct:${title || ''}` });
  };

  const appendToInFlightTriage = async ({
    targetId, targetTitle, messageId, text, images = [], imageBlocks = [], triageSessionId, entry,
  }) => {
    const controller = ctx.get('sessionController');
    if (!controller || typeof controller.prompt !== 'function') {
      triageLog(`APPEND-NO-CONTROLLER session=${targetId}`);
      return false;
    }
    // 先摘队列：不摘就会「分身判一遍 + 原生队列再投一遍」= 同一条消息执行两次
    try {
      if (typeof controller.updateQueue === 'function') {
        await controller.updateQueue({ sessionId: targetId, itemId: messageId, action: { kind: 'remove' } });
      }
      triageLog(`APPEND-REMOVE-OK session=${targetId} id=${messageId} triage=${triageSessionId}`);
    } catch (error) {
      // 已被 claim 进当前 step / 不在队列 → 交给原生路径，不重复投
      triageLog(`APPEND-REMOVE-FAIL session=${targetId} id=${messageId} err=${String((error && error.message) || error)}`);
      return false;
    }
    const count = Number((entry && entry.messageCount) || 1) + 1;
    if (entry) {
      entry.messageCount = count;
      entry.images = [...(entry.images || []), ...(images || [])];
      if ((images || []).length) entry.hasImage = true;
    }
    const paths = (images || []).filter((img) => img && img.path).map((img) => `- ${img.path}`);
    const appended = [
      `【分诊追加消息 · 第 ${count} 条】`,
      `你正在分诊的主线「${targetTitle || targetId}」又收到一条新消息（已从原生队列摘掉，不会自己排队）。`,
      '**两条一起判**：分别给出【分诊结论】A/B/C（各一行，各自 steer / 建线），不许漏掉任何一条。',
      '',
      '## 追加消息原文（逐字）',
      '```text',
      String(text || '（这条只有图片，没有文字）'),
      '```',
      ...(paths.length ? ['', '## 追加消息附带的图片（本地路径，需要时 read_image）', ...paths] : []),
    ].join('\n');
    try {
      await controller.prompt({
        requestId: `hub-triage-append-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        sessionId: String(triageSessionId),
        mode: 'steer',
        content: [{ type: 'text', text: appended }, ...(imageBlocks || [])],
      }, new AbortController().signal);
      triageLog(`APPEND-OK session=${targetId} triage=${triageSessionId}`);
      return true;
    } catch (error) {
      triageLog(`APPEND-FAIL session=${targetId} triage=${triageSessionId} err=${String((error && error.message) || error)}`);
    }
    // 兜底：分诊分身已收尾/不可达 → 直接 steer 主线（仍然不排队）
    return steerMainDirectly({
      sessionId: targetId, text, images, imageBlocks, reason: 'triage-append-fallback',
    });
  };

  const handleHumanMessage = (sessionId, messageData, via) => {
    try {
      if (!queueTriageEnabled) return;
      const data = messageData || {};
      const source = data.source || {};
      if (source.kind !== 'user') return; // 只拦真人 / agent 投递；插件协议消息（plugin:*）不动
      // 防套娃：我们插件自己投的消息 requestId 都是 hub- 开头（taskline_prompt / 群聊 /hub/prompt /
      // 分诊结论 / 各种提醒），这些由各自上游处理，这里一律跳过。
      // 注意 `agent-msg-` 不在此列 —— 那正是本需求要接管的跨 agent 消息。
      const rpcId = String(source.rpcId || '');
      if (/^hub-/.test(rpcId)) return;
      const id = String(sessionId || '');
      if (!id) return;
      // 2026-11-09：文字和图片**两个通道都要**（以前只取 text，图片整段丢失；
      // 纯图片消息还会在 `if (!text) return` 被彻底跳过 → 消息继续排队）。
      const parts = messagePartsOf(data.content, { attachmentsRoot: attachmentsRootOf() });
      const text = parts.text;
      const images = parts.images;
      const imageBlocks = parts.imageBlocks;
      if (!text && images.length === 0) return;
      const messageId = data.id !== undefined ? String(data.id) : '';
      const running = isRunningFast(id);
      const title = sessionTitleById(id);
      // 2026-11-11：消息来源 = 真人 / 其它 agent。agent 来源要按 A/B/C 分诊（用户令），
      // 不再像旧版那样一刀切跳过。
      const fromAgent = AGENT_MSG_RPC.test(rpcId) || /^【来自[\s]/.test(text);
      const senderTitle = fromAgent ? String((FROM_PREFIX.exec(text) || [])[1] || '').trim() : '';
      triageLog(`REC(${via}) id=${messageId} session=${id} running=${running} rpc=${rpcId} title=${title} from=${fromAgent ? `agent(${senderTitle || '?'})` : 'user'} images=${images.length} text=${(text || '(仅图片)').slice(0, 40).replace(/\s+/g, ' ')}`);
      // 2026-11-12 用户报「运行中发消息没有触发分诊，直接就发进去了」——根因就在下面这行旧逻辑：
      //   `if (!running) return;`
      // 实测证据（.hub/tmp/queue-triage.log）：
      //   06:23:15 REC(inbox) running=false → 06:23:16 REC(log) running=true
      //   06:26:49 REC(inbox) running=false → 06:26:49 REC(log) running=true
      //   06:42:46 REC(inbox) running=false → 06:42:47 REC(log) running=true → REMOVE-FAIL(no longer pending)
      // 同一条消息，inbox 通道（agent/inbox/inserted，用户按下发送那一刻）判 running=false 就 return，
      // ~2s 后 log 通道（session/event 的 user/message）才是 true，可那时消息已被 claim 进当前 step，
      // updateQueue(remove) 报 "queued item is no longer pending" → 分诊永远接不上。
      // 而 running=false 本身不可信：hub-desktop-ui/index.js:4184 的注释记着实测
      // 「agents 的 status 在工具执行瞬间恒为 false，连正在跑的会话也不标」。
      // → 不再拿 running 当前置闸。唯一可靠判据是「这条消息还在不在队列里」：
      //   不在队列 → pullFromQueueAndTriage 里 SKIP(not-queued)，不干预（消息已在主线跑，本来也摘不动）；
      //   在队列   → 摘出来分诊（这正是要接管的情况）。
      // running 仍然记进日志，便于对照。
      if (!title || isQueueTriageTitle(title)) return; // 分诊分身自己不再套分诊
      if (!messageId) return;
      if (alreadyTriaged(messageId)) { triageLog(`SKIP(dup) id=${messageId} session=${id}`); return; }
      // —— 防自激（2026-11-08 实机踩爆：分诊分身的 steer 回到主线又被当成用户消息分诊 → 无限套娃）——
      // 2026-11-11 收紧：以前只要 `text.startsWith('【来自')` 就跳过，把所有**正常**的 agent_message
      // 一起挡了。现在只挡「分诊线自己」的产物：
      //   ① 发信方标题带 queue分诊 / 在途分诊台账里的标题（分身投的【分诊结论】/交接摘要）；
      //   ② 正文本身是分诊产物（【分诊…】/ 插件兜底 steer / 插件给主线的接管提示）。
      // 其余 agent_message 一律进 A/B/C（用户令 2026-11-11）。
      const head = text.slice(0, 160);
      if ((fromAgent && (isTriageSenderTitle(senderTitle) || /queue分诊/.test(head)))
        || /^【分诊/.test(text) || /^【用户追加消息/.test(text)) {
        triageLog(`SKIP(self-steer) session=${id} from=${fromAgent ? `agent(${senderTitle || '?'})` : 'user'}`);
        return;
      }
      // 2026-12-28 用户令：给分身发的消息直接 steer 进它的对话，不需要分诊。
      // 其它 agent 的 agent_message 本来就以 steer 原生送达 → 放行，不另转发以免重复。
      // 真人从输入框发给运行中分身的消息默认排队 → 摘出队列并改走 steer。
      if (shouldSteerCloneMessage({ title, fromAgent })) {
        if (!messageId) return;
        if (alreadyTriaged(messageId)) { triageLog(`SKIP(dup) id=${messageId} session=${id}`); return; }
        markTriaged(messageId);
        setTimeout(() => {
          pullFromQueueThenSteer(id, messageId, text, title, images, imageBlocks)
            .then((ok) => {
              if (!ok) unmarkTriaged(messageId);
              triageLog(`CLONE-DIRECT-STEER session=${id} ok=${Boolean(ok)}`);
            })
            .catch((error) => { unmarkTriaged(messageId); triageLog(`CLONE-STEER-ERR ${String(error)}`); });
        }, 150);
        return;
      }
      if (fromAgent && title.includes('｜')) {
        triageLog(`SKIP(clone-native-steer) session=${id} from=${senderTitle || '?'}`);
        return;
      }
      // ② 该会话已有在途分诊（分身还没收尾）→ **并进那个分诊**，绝不退回裸排队
      //    （2026-11-09 用户令：所有消息都立即分诊；旧版在这里直接 return = 排队 2 分钟）。
      const active = [...queueTriageRegistry.entries()]
        .find(([, entry]) => String(entry && entry.targetId) === id);
      if (active) {
        const [triageSessionId, entry] = active;
        markTriaged(messageId);
        setTimeout(() => {
          appendToInFlightTriage({
            targetId: id, targetTitle: title, messageId, text, images, imageBlocks, triageSessionId, entry,
          }).catch((error) => { triageLog(`APPEND-ERR ${String(error)}`); });
        }, 150);
        return;
      }
    // 2026-11-09 用户令「不需要熔断」：整块熔断已删除。原先这里是「同一会话 10 分钟内起过 3 次分诊」
    // 就退化为直接 steer 主线；用户确认套娃问题已有守卫（上面 SKIP(self-steer) 会把
    // 【分诊…】【来自…｜queue分诊】【用户追加消息…】开头的文本挡在分诊门外），所以熔断不再需要。
    // 现在所有消息（真人 + 其它 agent）一律走下面的 pullFromQueueAndTriage → 立即分诊。
      // 稍等一拍让队列投影就位，再摘队列。先占位去重：双通道（inbox / log）不能把同一条判两遍。
      markTriaged(messageId);
      setTimeout(() => {
        pullFromQueueAndTriage(id, messageId, text, title, images, imageBlocks, { fromAgent, senderTitle })
          .then((ok) => { if (!ok) unmarkTriaged(messageId); })
          .catch((error) => { unmarkTriaged(messageId); triageLog(`PULL-ERR ${String(error)}`); });
      }, 150);
    } catch (error) {
      triageLog(`REC-ERR ${String(error)}`);
    }
  };

  const notifyCloneParent = async (project, parentName, text) => {
    try {
      const sessions = ctx.get('sessions');
      const list = sessions && typeof sessions.list === 'function' ? sessions.list() : [];
      const titles = ctx.get('sessionTitle');
      const titleOfSession = (session) => {
        try {
          const snap = titles && typeof titles.get === 'function' ? titles.get(session) : undefined;
          return String((snap && snap.title) || '');
        } catch { return ''; }
      };
      const parentTitle = `${project} · ${parentName}`;
      const parent = list.find((session) => titleOfSession(session) === parentTitle);
      if (!parent || !parent.id) {
        console.warn(`[hub-desktop-ui] clone guard: parent not found: ${parentTitle}`);
        return false;
      }
      const controller = ctx.get('sessionController');
      if (!controller || typeof controller.prompt !== 'function') return false;
      const live = await ensureLiveSession(ctx, controller, String(parent.id));
      if (!live || !live.ok) {
        console.warn(`[hub-desktop-ui] clone guard: parent not live: ${String(live && live.error)}`);
        return false;
      }
      await controller.prompt({
        requestId: `hub-clone-guard-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        sessionId: String(live.session.id),
        mode: 'queue',
        content: [{ type: 'text', text }],
      }, new AbortController().signal);
      return true;
    } catch (error) {
      console.warn(`[hub-desktop-ui] clone guard notify failed: ${String(error)}`);
      return false;
    }
  };


  // ── 2026-11-10（改点 3）：分诊步级看门狗 —— 禁止在分诊里做研究 ──────────────
  // 实测：18:02 那次分诊端到端 175 s，其中 4/6 步在做代码研究（读文件、翻实现），
  // 判定本身只要 37.7 s。分诊任务书已经把上下文全塞进去了，再读代码纯属浪费。
  // 做法：记录分诊会话有没有调用过任一种「交付工具」；回合结束时若一次都没调，
  // 说明它去做研究了 → 往 next-step 塞一句「立刻判定，不许再研究」，最多 2 次防死循环。
  // 只提示、不改判定逻辑，风险低。
  const triageDelivered = new Set();  // 已调用过交付工具的分诊会话
  const triageNudges = new Map();     // 分诊会话 -> 已提醒次数
  const TRIAGE_NUDGE_MAX = 2;
  const DELIVERY_TOOLS = new Set(['taskline_prompt', 'taskline_create', 'agent_message', 'send_message']);
  try {
    ctx.on('tools/pre-execute', (exec, next) => {
      try {
        const id = String((exec && exec.agent && exec.agent.id) || '');
        if (id && queueTriageRegistry.has(id)) {
          const toolName = exec.name
            || (exec.tool && exec.tool.name)
            || (exec.call && exec.call.name) || '';
          if (DELIVERY_TOOLS.has(String(toolName))) triageDelivered.add(id);
        }
      } catch (error) { /* 记录失败绝不影响工具执行 */ }
      return next();
    });

    ctx.on('agent/turn-stopping', ({ agent }) => {
      try {
        const id = String((agent && agent.id) || '');
        if (!id || !queueTriageRegistry.has(id)) return;   // 只管分诊会话
        if (triageDelivered.has(id)) return;                // 已经投递过，正常结束
        const count = triageNudges.get(id) || 0;
        if (count >= TRIAGE_NUDGE_MAX) return;             // 防死循环
        triageNudges.set(id, count + 1);
        if (!agent.inbox || typeof agent.inbox.append !== 'function') return;
        agent.inbox.append('next-step', noticeMessage(
          '【分诊 · 立刻判定】你这一轮没有调用任何投递工具（`taskline_prompt` / `taskline_create` / `agent_message`）。\n'
          + '分诊只做判定，**不要读代码、不要查文件、不要做研究**——上下文已经在任务书里给全了。\n'
          + '现在立刻三选一：A → `taskline_prompt`（mode:"steer"）；B → `taskline_create`；'
          + 'C → 直接在正文写「【分诊结论】C」然后结束。',
          'triage-nudge',
        ));
        triageLog(`NUDGE session=${id} count=${count + 1}`);
      } catch (error) {
        triageLog(`NUDGE-ERR ${String(error)}`);
      }
    });
  } catch (error) {
    // 看门狗挂不上不能挡分诊主流程
    triageLog(`NUDGE-REGISTER-FAIL ${String(error)}`);
  }

  return {
    isSessionRunning,
    lastEventRunning,
    pendingDispatchesOf,
    recordDispatch,
    queueTriageTitleFor,
    spawnQueueTriage,
    finalizeQueueTriage,
    notifyQueueTriageCaller,
    fallbackDeliverToTarget,
    memberStatusPanel,
    scanPendingUserMessages,
    routingWatermarkPath,
    readWatermark,
    writeWatermark,
    clearTriageSweep,
    scheduleTriageSweep,
    readTriageEvents,
    inspectTriageSession,
    finishTriage,
    recheckQueueTriage,
    triageLog,
    isRunningFast,
    sessionTitleById,
    pullFromQueueAndTriage,
    steerMainDirectly,
    pullFromQueueThenSteer,
    appendToInFlightTriage,
    handleHumanMessage,
    notifyCloneParent,
  };
}
