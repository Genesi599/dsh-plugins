/**
 * dsh-desktop-watchdog · window-state —— 启动后把桌面主窗口恢复成最大化。
 *
 * ## 为什么需要这个模块（根因）
 * DeepSeek Harness 的 Electron 外壳**完全不持久化窗口状态**：
 *   - `lib/main.js:20103` `createWindow()` 的 BrowserWindow 参数写死 `width: 1280, height: 820`
 *     （`:20105-20106`），既没有 restore 上次 bounds，也没有 `maximize` / `fullscreen` 参数，
 *     窗口退出时也没有任何保存动作（全文件只有 `getBounds()` 一处，在 :20747，用途是截图，不是存档）。
 *   - userData 里的外壳设置 `%APPDATA%\DSH Desktop\desktop\settings.json` 的 schema
 *     （`lib/main.js:18364-18399`）只有一个键 `updates.allowTestAuthPopupWindow`，
 *     校验不通过还会整份退回默认值 —— 没有任何窗口键可以用。
 *   - 外壳也没有"全屏"入口：win32 的应用菜单被替换成只含隐藏 devtools 快捷键的两项
 *     （`lib/main.js:21006-21011`），没有 View 菜单 / togglefullscreen / F11；
 *     preload 只把 `windowFullscreen`（`dsh-desktop:window-fullscreen`）当**通知**往渲染层发，
 *     `lib/preload-app.cjs` 里没有反向 API —— 渲染层/插件都改不了窗口状态。
 * 结果：每次重启都开成 1280×820 的普通窗口，用户得手动再最大化一次（本机实测：
 * 最大化时 `IsZoomed=true`、rect `-7,-7 1477x880`；`ShowWindow(SW_RESTORE)` 之后回到
 * `85,23 1293x827` ≈ 默认 1280×820 经 DPI 缩放，就是启动时那个尺寸）。
 *
 * ## 为什么不直接改 app.asar
 * ① 它是签名安装包的一部分（`resources/app.asar`，213 MB），每次自动更新整包替换，补丁活不过一次更新；
 * ② 我们只有 Host 侧（独立子进程）的代码，够不着 BrowserWindow。
 * 所以走 Win32：Host 启动后起一个**零窗口**的 `wscript → PowerShell`（与
 * `scheduleDesktopRestart()` 同一套隐藏启动方式，实测不产生 conhost/终端窗口），
 * 等主窗口出现后 `ShowWindow(SW_MAXIMIZE)`。
 *
 * ## 只对「应用刚启动」生效
 * 窗口宿主进程（Electron 主进程）的启动时间距现在超过 `freshLaunchSeconds` 就跳过：
 * Host 单独重启时窗口本来就活着，不能把用户手动调好的窗口又拉成最大化。
 *
 * @module dsh-desktop-watchdog/window-state
 */
import { spawn } from 'node:child_process';
import { appendFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const APP_PROCESS = 'DeepSeek Harness';

/** 默认参数：等窗口最多 30 s；应用启动超过 180 s 视为「不是新启动」。 */
const DEFAULTS = {
  processName: APP_PROCESS,
  waitSeconds: 30,
  freshLaunchSeconds: 180,
  minWindowWidth: 900,
};

function psQuote(value) {
  return `'${String(value).replaceAll("'", "''")}'`;
}

/**
 * 生成 PowerShell 脚本正文（只含 ASCII，避免 PowerShell 5.1 按本地代码页读错）。
 * 抽出来是为了可以在离线测试里断言生成结果，不必真的动窗口。
 * @param {object} [options] - 见 {@link maximizeDesktopWindowOnStart}。
 * @returns {string} 以 CRLF 连接的脚本行。
 */
export function buildMaximizeScript(options = {}) {
  const o = { ...DEFAULTS, ...options };
  const log = o.logPath || join(process.env.LOCALAPPDATA || tmpdir(), 'AI-Agent-Hub', 'dsh-window-state.log');
  const lines = [
    `$log = ${psQuote(log)}`,
    // Get-Process 找不到目标时返回 $null；不设 ErrorAction 会往 stderr 刷红字
    `$ErrorActionPreference = 'SilentlyContinue'`,
    `function Note($m) { Add-Content -Path $log -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) }`,
    `Note 'window-state: watcher start'`,
    // ShowWindow(SW_MAXIMIZE=3) 是唯一需要的外部调用；IsZoomed 用来给日志一个可核验的结论
    `Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class DshWinState{[StructLayout(LayoutKind.Sequential)]public struct RECT{public int L,T,R,B;}[DllImport("user32.dll")]public static extern bool ShowWindow(IntPtr h,int c);[DllImport("user32.dll")]public static extern bool IsZoomed(IntPtr h);[DllImport("user32.dll")]public static extern bool GetWindowRect(IntPtr h,ref RECT r);}'`,
    // MainWindowHandle 只对**已可见**的顶层窗口非零，所以这同时兼作「等窗口显示出来」
    `$deadline = (Get-Date).AddSeconds(${Number(o.waitSeconds)})`,
    `$proc = $null`,
    `while ((Get-Date) -lt $deadline) {`,
    `  $proc = Get-Process -Name ${psQuote(o.processName)} | Where-Object { $_.MainWindowHandle -ne 0 } | Sort-Object StartTime | Select-Object -Last 1`,
    `  if ($proc) { break }`,
    `  Start-Sleep -Milliseconds 200`,
    `}`,
    `if (-not $proc) { Note 'window-state: no visible main window before timeout, skip'; exit 0 }`,
    `$h = [IntPtr]$proc.MainWindowHandle`,
    `$rect = New-Object DshWinState+RECT`,
    `[void][DshWinState]::GetWindowRect($h, [ref]$rect)`,
    `$width = $rect.R - $rect.L`,
    `$age = ((Get-Date) - $proc.StartTime).TotalSeconds`,
    `Note ('window-state: pid=' + $proc.Id + ' hwnd=' + $h + ' appAge=' + [math]::Round($age, 1) + 's width=' + $width)`,
    `if ($age -gt ${Number(o.freshLaunchSeconds)}) { Note 'window-state: app already running (host-only restart), keep current geometry'; exit 0 }`,
    `if ($width -lt ${Number(o.minWindowWidth)}) { Note 'window-state: window too small (welcome/dialog), skip'; exit 0 }`,
    `if ([DshWinState]::IsZoomed($h)) { Note 'window-state: already maximized'; exit 0 }`,
    `[void][DshWinState]::ShowWindow($h, 3)`,
    `Start-Sleep -Milliseconds 500`,
    `[void][DshWinState]::GetWindowRect($h, [ref]$rect)`,
    `Note ('window-state: maximized=' + [DshWinState]::IsZoomed($h) + ' rect=' + $rect.L + ',' + $rect.T + ' ' + ($rect.R - $rect.L) + 'x' + ($rect.B - $rect.T))`,
  ];
  return lines.join('\r\n');
}

/**
 * 启动隐藏看门狗，把桌面主窗口恢复为最大化（仅当应用是刚启动时）。
 *
 * 非 win32 直接返回 false；任何失败只 warn，不影响 Host 启动。
 * @param {object} [options]
 * @param {string} [options.logPath] - 结论日志，默认 `%LOCALAPPDATA%\AI-Agent-Hub\dsh-window-state.log`。
 * @param {string} [options.processName] - 窗口宿主进程名，默认 `DeepSeek Harness`。
 * @param {number} [options.waitSeconds] - 等窗口出现的上限，默认 30。
 * @param {number} [options.freshLaunchSeconds] - 超过这么久就认为不是新启动，默认 180。
 * @param {number} [options.minWindowWidth] - 窗口窄于此值视为欢迎窗/对话框，跳过，默认 900。
 * @returns {boolean} 是否已经把看门狗拉起来。
 */
export function maximizeDesktopWindowOnStart(options = {}) {
  if (process.platform !== 'win32') return false;
  const o = { ...DEFAULTS, ...options };
  const log = o.logPath || join(process.env.LOCALAPPDATA || tmpdir(), 'AI-Agent-Hub', 'dsh-window-state.log');
  try {
    mkdirSync(join(log, '..'), { recursive: true });
  } catch { /* 日志目录建不出来就算了，不影响主流程 */ }
  const ps1 = join(tmpdir(), 'dsh-window-maximize.ps1');
  const vbs = join(tmpdir(), 'dsh-window-maximize-hidden.vbs');
  const vbsLines = [
    `' Hidden launcher for dsh-window-state (no console window).`,
    `Set sh = CreateObject("WScript.Shell")`,
    // VBS 必须单行 Run：多行续行符会语法错；0 = 隐藏，False = 不等结束
    `sh.Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""${ps1.replaceAll('"', '""')}""", 0, False`,
  ];
  try {
    writeFileSync(ps1, buildMaximizeScript({ ...o, logPath: log }), 'utf8');
    writeFileSync(vbs, vbsLines.join('\r\n'), 'utf8');
    // wscript 是 GUI 子系统宿主，不会创建 conhost —— 这是「重启时一堆命令行弹窗」的根因修法
    const child = spawn('wscript.exe', ['//B', '//NoLogo', vbs], {
      detached: true, stdio: 'ignore', windowsHide: true,
    });
    child.unref();
    return true;
  } catch (error) {
    try {
      appendFileSync(log, `window-state: watcher spawn failed: ${String(error)}\r\n`);
    } catch { /* 日志不可写就算了 */ }
    console.warn(`[hub-desktop-ui] window-state watcher failed: ${String(error)}`);
    return false;
  }
}
