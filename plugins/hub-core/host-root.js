/**
 * AI-Agent-Hub 仓库根目录定位。
 *
 * 2026-11-09 从 hub-desktop-ui/index.js 抽出（原 L1351-1394）。行为保持不变：
 *   ① 环境变量 DSH_HUB_ROOT 显式指定（最强）
 *   ② import.meta.url 推导（realpath 兜住 junction）
 *   ③ Error 堆栈里的真实文件路径（cordis loader 给虚拟地址时堆栈往往仍是真路径）
 *   ④ workspaceRegistry 里第一个带 .hub/projects + .git 的 workspace
 *   ⑤ process.cwd()
 *
 * 拆分注意：本模块**不知道**调用方是哪个插件，所以第 ③ 步的堆栈匹配用了通用模式
 * （`.hub-core|hub-desktop-ui|project-room` 任一命中即可）。
 */
import { existsSync, realpathSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const looksLikeHubRoot = (root) => {
  try {
    return Boolean(root && existsSync(join(root, '.hub', 'projects')) && existsSync(join(root, '.git')));
  } catch {
    return false;
  }
};

/** 插件包自身所在的仓库根（找不到返回空串）。 */
export const PLUGIN_REPO_ROOT = (() => {
  // ① 环境变量
  if (process.env.DSH_HUB_ROOT && looksLikeHubRoot(process.env.DSH_HUB_ROOT)) {
    return process.env.DSH_HUB_ROOT;
  }
  // ② import.meta.url（本文件在 <repo>/dsh/plugins/hub-core/host-root.js）
  try {
    const here = realpathSync(fileURLToPath(import.meta.url));
    const root = resolve(dirname(here), '..', '..', '..');
    if (looksLikeHubRoot(root)) return root;
  } catch { /* ignore */ }
  // ③ Error 堆栈里的真实路径（兼容旧插件目录名）
  try {
    const line = String(new Error().stack).split('\n')
      .find((l) => /(hub-core|hub-desktop-ui|project-room)[\\/](lib[\\/])?(index|host-root)\.js/.test(l)) || '';
    const m = /(?:file:\/\/\/)?([A-Za-z]:[^\s()]*(?:hub-core|hub-desktop-ui|project-room)[\\/](?:lib[\\/])?(?:index|host-root)\.js)/.exec(line);
    if (m) {
      const here = realpathSync(decodeURIComponent(m[1]));
      const root = resolve(dirname(here), '..', '..', '..');
      if (looksLikeHubRoot(root)) return root;
    }
  } catch { /* ignore */ }
  return '';
})();

/** hostRoot 判定来源（诊断用）。 */
export const HOST_ROOT_VIA = PLUGIN_REPO_ROOT
  ? `plugin-repo (${PLUGIN_REPO_ROOT})`
  : 'workspace-registry-fallback';

/**
 * 取仓库根：优先插件自身所在仓库，其次 workspaceRegistry 里第一个合格 workspace，
 * 兜底 process.cwd()。
 */
export function hostRoot(hub) {
  if (PLUGIN_REPO_ROOT) return PLUGIN_REPO_ROOT;
  try {
    const registry = hub && typeof hub.get === 'function' ? hub.get('workspaceRegistry') : null;
    const list = registry && typeof registry.list === 'function' ? registry.list() : [];
    const paths = (list || []).map((workspace) => workspace && workspace.path).filter(Boolean);
    // 2026-12-19：优先「带 hub 插件源码的仓库」= 真正的 hub 根（AI-Agent-Hub）。
    // 装进 profile node_modules 的副本跑不到 ②/③ 锚点（不在仓库目录里）→ 走本兜底；
    // 实机 registry 第一个合格工作区是 D:\\Projects\\scifork-bone（也带 .hub+ .git），
    // 旧写法会整树读写错仓库（手机端头像只剩内置默认表 → 多数显示 🤖，order/pinned 也写错地方）。
    const candidates = paths.filter((path) => looksLikeHubRoot(path));
    const ownsHubPlugins = (path) => existsSync(join(path, 'dsh', 'plugins', 'hub-core')) || existsSync(join(path, 'dsh', 'plugins', 'hub-sync-bridge'));
    const hit = candidates.find(ownsHubPlugins) || candidates[0];
    if (hit) return hit;
    const first = paths[0];
    if (first) return first;
  } catch { /* ignore */ }
  return process.cwd();
}

/** `.hub/projects` 目录路径。 */
export function projectsDir(hub, project) {
  return join(hostRoot(hub), '.hub', 'projects', String(project || ''));
}

/** 某项目的黑板路径。 */
export function boardPath(hub, project) {
  return join(projectsDir(hub, project), 'board.md');
}

/** 某项目的任务台账路径。 */
export function tasksPath(hub, project) {
  return join(projectsDir(hub, project), 'tasks.json');
}

/** 某项目的消息归线表路径。 */
export function routingPath(hub, project) {
  return join(projectsDir(hub, project), 'routing.json');
}

/** 某项目的分身交接档案目录。 */
export function handoffsDir(hub, project) {
  return join(projectsDir(hub, project), 'clone-handoffs');
}
