/**
 * dsh-hub-suite —— AI-Agent-Hub 插件套装的运行时入口
 *
 * 这个包不只是依赖清单：`install.mjs` 负责装（改 profile 的 package.json、选包管理器、
 * 写 dsh.profile.bundles），`cordis.patch.yml` 负责挂四个 host-only 插件，
 * 这里的 `index.js` 负责**装完之后的自检**——注册 `/suite` 命令，
 * 逐个 profile 检查八个组成包是否都在依赖里，报告缺哪个。
 *
 * 为什么需要它：套装是「八个包 + 一次性登记 bundles」，任何一步没做成，
 * 表现都是「某个功能不见了」而不是报错，用户很难自己定位。这条命令把
 * 缺失项直接列出来，附上补齐用的命令。
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

export const name = 'ai-agent-hub-suite';

/** 只用到 commands；拿不到就不注册，不报错。 */
export const inject = ['commands'];

/** 套装里的八个组成包。前四个由 cordis.patch.yml 挂载，后四个各自是 bundle。 */
const PACKAGES = [
  'dsh-hub-reminders',
  'dsh-hub-tool-policy',
  'dsh-hub-curator',
  'dsh-hub-branch',
  'dsh-hub-desktop-ui',
  'dsh-project-room',
  'dsh-hub-callout',
  'dsh-hub-quota-panel',
];

/** 前四个是 host-only，靠 patch 挂；后四个要单独登记成 bundle 才会加载。 */
const BUNDLE_REQUIRED = [
  'dsh-hub-desktop-ui',
  'dsh-project-room',
  'dsh-hub-callout',
  'dsh-hub-quota-panel',
];

function dshHome() {
  return process.env.DSH_HOME && process.env.DSH_HOME.trim() !== ''
    ? process.env.DSH_HOME.trim()
    : join(homedir(), '.dsh');
}

/** 列出所有带 package.json 的 profile 目录名。 */
function listProfiles() {
  const root = join(dshHome(), 'profiles');
  if (!existsSync(root)) return [];
  try {
    return readdirSync(root, { withFileTypes: true })
      .filter((d) => d.isDirectory())
      .map((d) => d.name)
      .filter((n) => existsSync(join(root, n, 'package.json')));
  } catch {
    return [];
  }
}

function readProfile(name) {
  const file = join(dshHome(), 'profiles', name, 'package.json');
  const raw = readFileSync(file, 'utf8');
  return JSON.parse(raw.replace(/^\uFEFF/, ''));
}

function bundlesOf(pkg) {
  const dsh = pkg?.dsh;
  const profile = dsh?.profile;
  const list = profile?.bundles;
  return Array.isArray(list) ? list : [];
}

/** 检查单个 profile，返回一行摘要 + 需要补齐的包名。 */
function checkProfile(name) {
  let pkg;
  try {
    pkg = readProfile(name);
  } catch (error) {
    return { line: `  ${name}: 读取 package.json 失败（${error?.message ?? error}）`, missing: [] };
  }
  const deps = pkg?.dependencies ?? {};
  const bundles = bundlesOf(pkg);
  const missing = PACKAGES.filter((p) => !(p in deps));
  const notBundled = BUNDLE_REQUIRED.filter((p) => p in deps && !bundles.includes(p));
  const parts = [];
  if (missing.length === 0) parts.push('八个包齐全');
  else parts.push(`缺 ${missing.length} 个：${missing.join('、')}`);
  if (notBundled.length > 0) parts.push(`未登记 bundle：${notBundled.join('、')}`);
  return { line: `  ${name}: ${parts.join('；')}`, missing: [...missing, ...notBundled] };
}

function report() {
  const profiles = listProfiles();
  if (profiles.length === 0) {
    return {
      type: 'error',
      message: `没有在 ${join(dshHome(), 'profiles')} 下找到任何 profile。先启动一次 DSH，再运行这条命令。`,
    };
  }
  const results = profiles.map(checkProfile);
  const broken = results.filter((r) => r.missing.length > 0);
  const head = broken.length === 0
    ? `套装完整：${profiles.length} 个 profile 都装齐了。`
    : `有 ${broken.length} 个 profile 需要补装。`;
  const lines = [head, '', ...results.map((r) => r.line)];
  if (broken.length > 0) {
    lines.push('', '补齐：在终端运行 `npx dsh-hub-suite`，然后重启 DSH。');
  }
  return { type: broken.length === 0 ? 'success' : 'error', message: lines.join('\n') };
}

export function apply(ctx) {
  if (ctx?.commands?.register === undefined) return;
  ctx.commands.register({
    name: 'suite',
    description: '检查 AI-Agent-Hub 套装在每个 DSH profile 里的安装完整性',
    async handler() {
      try {
        return report();
      } catch (error) {
        return { type: 'error', message: `套装自检失败：${error?.message ?? error}` };
      }
    },
  });
}