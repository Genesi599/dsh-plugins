/**
 * dsh-desktop-watchdog — DeepSeek Harness 桌面端的重启看门狗。
 *
 * 2026-11-09 从 hub-desktop-ui/index.js 的 scheduleDesktopRestart()（原 L135-231）整块搬出。
 * 行为与原来完全一致：
 *   ① 90 秒防抖（%LOCALAPPDATA%\AI-Agent-Hub\dsh-restart.last）
 *   ② 写隐藏 VBS + PowerShell watchdog（%TEMP%\dsh-restart.ps1 / dsh-restart-hidden.vbs）
 *   ③ Node 侧 spawn('wscript.exe', ['//B','//NoLogo', vbs], { detached: true, stdio: 'ignore', windowsHide: true })
 *      —— wscript 是 GUI 子系统宿主，**不创建 conhost**；这修掉了「重启时一堆命令行弹窗」
 *   ④ VBS 里的 PowerShell：温和 CloseMainWindow → 8s 后强杀兜底 → 重新拉起 → explorer 兜底 → 写日志
 *
 * 为什么不自己 spawn 一个 cmd 再看门：Electron 的 Chromium 把浏览器进程放进
 * KILL_ON_JOB_CLOSE 的 Windows Job Object，spawn 的子进程也在里面；taskkill 主进程时
 * 看门狗会被 Job 一起收走，于是「应用关了但没重启」。所以必须用**脱离进程树**的
 * wscript（detached + stdio:ignore 已达成同样效果，且不经过 schtasks）。
 *
 * @returns {boolean} 是否已安排重启。
 */
import { spawn } from 'node:child_process';
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

// 2026-11-11：窗口状态（启动即最大化）与重启看门狗同属「桌面外层行为」，放在同一个包里；
// 根因与修法见 window-state.js 顶部注释。
export { buildMaximizeScript, maximizeDesktopWindowOnStart } from './window-state.js';

export const PACKAGE_VERSION = '0.1.0';

export function scheduleDesktopRestart() {
  const base = process.env.LOCALAPPDATA;
  if (!base) return false;
  const exeDir = join(base, 'Programs', 'DeepSeek Harness');
  const exe = join(exeDir, 'DeepSeek Harness.exe');
  if (!existsSync(exe)) {
    console.warn(`[hub-desktop-ui] restart exe not found: ${exe}`);
    return false;
  }
  const logDir = join(base, 'AI-Agent-Hub');
  const log = join(logDir, 'dsh-restart.log');
  const task = 'AIAgentHub-DshRestart';
  // 2026-10-26 防抖（用户连点两次快速重启 → 两次重启相隔 14s，第二次强杀了刚起来的
  // 新实例，Electron 主进程把宿主子进程退出当崩溃弹 "unavailable" 对话框）：
  // 90 秒内只允许一次重启，用落盘时间戳跨进程判定。
  const lastMark = join(logDir, 'dsh-restart.last');
  const now = Date.now();
  try {
    mkdirSync(logDir, { recursive: true });
    if (existsSync(lastMark)) {
      const prev = Number(readFileSync(lastMark, 'utf8').trim());
      // 2026-11-12：90s → 25s。重启本身已能判定「新实例起来了」（见下方 $fresh 逻辑），
      // 成功后会删掉这个标记，所以 25s 只防连点，不再挡住「起来后再重启一次」。
      if (Number.isFinite(prev) && now - prev < 25000) {
        appendFileSync(log, `${new Date().toISOString()} restart debounced (${Math.round((now - prev) / 1000)}s since last)\r\n`);
        return 'debounced'; // 2026-11-10 修：调用方判断 `scheduled === 'debounced'`，返回 boolean true 时该判断永远不成立
      }
    }
    writeFileSync(lastMark, String(now));
    appendFileSync(log, `\r\n=== ${new Date().toISOString()} restart requested (host pid ${process.pid}) ===\r\n`);
  } catch (error) {
    console.warn(`[hub-desktop-ui] restart log unavailable: ${String(error)}`);
  }

  // .ps1 只放 ASCII，避免 PowerShell 5.1 按本地代码页读错
  const ps1 = join(tmpdir(), 'dsh-restart.ps1');
  const psLines = [
    `$log = '${log.replaceAll("'", "''")}'`,
    '$script:sw = [Diagnostics.Stopwatch]::StartNew()',
    'function Note($m) { Add-Content -Path $log -Value ((Get-Date -Format \'HH:mm:ss\') + \' +\' + (\'{0:N1}\' -f $script:sw.Elapsed.TotalSeconds) + \'s \' + $m) }',
    'Note \'watchdog start\'',
    // 只留 0.8s 让 POST 的响应先回到浏览器
    'Start-Sleep -Milliseconds 800',
    // 2026-10-26 温和关闭优先：CloseMainWindow 走 WM_CLOSE，Electron 正常退出，
    // 不触发 "host stopped unexpectedly" 崩溃对话框；8s 后仍活着的才强杀兜底。
    'Get-Process -Name \'DeepSeek Harness\' -ErrorAction SilentlyContinue | ForEach-Object { $null = $_.CloseMainWindow() }',
    'Note \'close requested\'',
    '$deadline = (Get-Date).AddSeconds(2.5)',
    'while ((Get-Date) -lt $deadline -and @(Get-Process -Name \'DeepSeek Harness\' -ErrorAction SilentlyContinue).Count -gt 0) { Start-Sleep -Milliseconds 150 }',
    'Get-Process -Name \'DeepSeek Harness\' -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue',
    'Note \'old processes closed (force only if needed)\'',
    // 给 Chromium 的 user-data-dir 单实例锁一点释放时间（之前是「一关就抢」，新实例可能直接退出）
    'Start-Sleep -Milliseconds 1500',
    // 轮询等旧进程真正退干净（单实例锁还占着的话新实例会直接 exit 0），通常 <1s
    '$deadline = (Get-Date).AddSeconds(2.5)',
    'while ((Get-Date) -lt $deadline -and @(Get-Process -Name \'DeepSeek Harness\' -ErrorAction SilentlyContinue).Count -gt 0) { Start-Sleep -Milliseconds 150 }',
    // 2026-11-12 用户报「重启只关闭不启动、每次都要手动开」：
    // 老实现 `Start-Process -FilePath <exe>` 不带 -WindowStyle，隐藏 PowerShell 拉起的子进程会继承
    //「隐藏」窗口状态（Electron 主窗口带了 SW_HIDE，看着像没启动）；而且只数进程总数，会把还没退干净的
    // 旧实例当成启动成功（日志里 running after relaunch: 1 实际是旧进程）。
    // 现在：-WindowStyle Normal + -WorkingDirectory，并用 StartTime 判定「确实起了新实例」，失败再试一次。
    '$launchAt = Get-Date',
        // 2026-11-12 用户报「还是没有自动启动」：Start-Process 从隐藏 PowerShell 里拉起时，
    // Chromium 拿不到正常桌面上下文，新进程起来 ~1s 就自己退了（日志里 fresh=1 / total=0）。
    // 改成写一个 VBS 用 wscript（GUI 宿主）sh.Run(exe, 1, False) —— 和用户从开始菜单点开等价。
    // 2026-11-12 用户问「是不是重启程序和 DSH 一起被关了」——脚本没被关（日志一路写到 watchdog end），
    // 但 wscript 拉起的实例 1 秒内自己退（和 Start-Process 同一个病），后来那个进程其实是用户手动起的。
    // 改成 **explorer.exe 拉起**：和用户双击/开始菜单完全同一条路径，进程挂在 explorer 下，
    // 既不在我们的进程树里，也不继承我们这层隐藏宿主的环境。
    `try { Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + '${exe}' + '"'); Note 'relaunch issued (via explorer)' } catch { Note ('relaunch failed: ' + $_.Exception.Message) }`,
    '$fresh = @()',
    '$deadline = (Get-Date).AddSeconds(30)',
    'while ((Get-Date) -lt $deadline) {',
    "  $fresh = @(Get-Process -Name 'DeepSeek Harness' -ErrorAction SilentlyContinue | Where-Object { $_.StartTime -gt $launchAt })",
    '  if ($fresh.Count -gt 0) { break }',
    '  Start-Sleep -Milliseconds 200',
    '}',
        // 重试同样走 wscript；再不行才 explorer 兜底
    `if ($fresh.Count -eq 0) { try { Start-Sleep -Seconds 2; Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + '${exe}' + '"'); Note 'relaunch retried (explorer)' } catch { Note ('retry failed: ' + $_.Exception.Message) } }`,
    'if ($fresh.Count -eq 0) {',
    '  $deadline = (Get-Date).AddSeconds(20)',
    '  while ((Get-Date) -lt $deadline) {',
    "    $fresh = @(Get-Process -Name 'DeepSeek Harness' -ErrorAction SilentlyContinue | Where-Object { $_.StartTime -gt $launchAt })",
    '    if ($fresh.Count -gt 0) { break }',
    '    Start-Sleep -Milliseconds 200',
    '  }',
    '}',
    "$n = @(Get-Process -Name 'DeepSeek Harness' -ErrorAction SilentlyContinue).Count",
    'Note ("new instances after launch: " + $fresh.Count + " / total: " + $n)',
    '$n = $fresh.Count',
    // 兜底：explorer 起的进程父级是 explorer.exe，也不在这条进程树里
    `if ($n -eq 0) { try { Start-Process -FilePath 'explorer.exe' -ArgumentList '"${exe}"'; Note 'explorer fallback issued' } catch { Note ('explorer fallback failed: ' + $_.Exception.Message) } }`,
    // 2026-11-09：不再用计划任务托管 watchdog（schtasks 每次调用都会拉起 conhost，是弹窗来源之一），
    // 改由 Node 直接 spawn wscript（GUI 宿主，无控制台）。
    // 新实例确认起来 → 解锁下一次重启（25s 防抖标记只在「没起来」时才留到自然过期）
    `if ($fresh.Count -gt 0) { try { Remove-Item -LiteralPath '${lastMark}' -Force -ErrorAction SilentlyContinue; Note 'debounce mark cleared' } catch { } }`,
    'Note \'watchdog end\'',
  ];

  // 2026-11-09 弹窗修复（用户报「DSH 重启/闲置后弹一堆命令行窗口」）：本机默认控制台宿主是
  // Windows Terminal，计划任务里直接起 powershell.exe **即使带 -WindowStyle Hidden 也会弹一个
  // 完整 Terminal 窗口**（-WindowStyle 只对旧 conhost 生效，实测 11-09：新建临时任务
  // `powershell.exe -WindowStyle Hidden -Command "Start-Sleep 6"` → 观察到一个 WindowsTerminal
  // 可见窗口，标题「管理员: ...powershell.exe」）。改由 `wscript //B` 的隐藏 VBS 代生：
  // WshShell.Run(cmd, 0, False) 走 STARTF_USESHOWWINDOW，全程零窗口（与 launchers/*_hidden.vbs 同款，
  // 同法实测无窗口）。VBS 必须单行 Run 调用（多行续行符会 VBScript 语法错）。
  const vbs = join(tmpdir(), 'dsh-restart-hidden.vbs');
  const vbsLines = [
    `' Hidden launcher for ${task} (no console window). 2026-11-09`,
    `Set sh = CreateObject("WScript.Shell")`,
    `sh.Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ""${ps1.replaceAll('"', '""')}""", 0, False`,
  ];

  try {
    writeFileSync(ps1, psLines.join('\r\n'), 'utf8');
    writeFileSync(vbs, vbsLines.join('\r\n'), 'utf8');
      // 2026-11-09 弹窗根因修复（用户报「重启 DSH 时还是有好多命令行弹窗」）：
      // 原来走 schtasks create + run（+ 失败时 delete）= **3 次 schtasks.exe 调用**，
      // 每次 execFileSync 都会拉起一个 conhost.exe —— 即使带 windowsHide，conhost 进程照样创建，
      // 在 Windows Terminal 作默认终端的机器上其中一个会以可见窗口出现。实测重启瞬间抓到
      // 6 个 conhost（21:29:33.969，StartTime 21:29:34，与 watchdog 启动同秒）。
      // 改用 Node 直接 spawn wscript（GUI 子系统宿主，**不会创建 conhost**）+ 隐藏 VBS 起 PowerShell：
      // 计划任务那层只是为了「脱离 DSH 进程树」，detached + stdio:ignore 已经能达成同样效果。
      const child = spawn('wscript.exe', ['//B', '//NoLogo', vbs], {
        detached: true, stdio: 'ignore', windowsHide: true,
      });
      child.unref();
      return 'scheduled';
    } catch (error) {
      console.warn(`[hub-desktop-ui] restart watchdog failed: ${String(error)}`);
      try { appendFileSync(log, `restart watchdog failed: ${String(error)}\r\n`); } catch { /* log 不可写就算了 */ }
      return false;
    }
}
