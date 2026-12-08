/**
 * hue-fix.js — 运行时修复项目色相不一致
 * 
 * 在 client.js 的 apply() 末尾 import 此文件。
 * 它通过 MutationObserver 监听 DOM，把所有项目名元素的颜色
 * 强制替换为纯哈希值，绕过 combo script 缓存问题。
 */
(function() {
  if (typeof window === 'undefined') return;
  
  function projectHue(seed) {
    let hash = 0;
    for (const ch of String(seed)) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
    return hash % 360;
  }
  
  function normalizeSeed(s) {
    s = String(s ?? '');
    s = s.replace(/[\u200B-\u200F\uFEFF\uFE0E\uFE0F\u20E3]/g, '');
    s = s.replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}]/gu, '');
    return s.replace(/\s+/g, '').trim();
  }
  
  function fixColor(el) {
    const text = el.textContent.trim();
    if (!text || text.length > 30) return;
    // 只处理看起来像项目名的元素（中文或英文短词）
    if (!/[\u4e00-\u9fff]/.test(text) && !/^[A-Za-z]/.test(text)) return;
    const hue = projectHue(normalizeSeed(text));
    const color = 'hsl(' + hue + ' 50% 68%)';
    if (el.style.color !== color) {
      el.style.color = color;
    }
  }
  
  function fixAll() {
    // 侧栏项目名
    document.querySelectorAll('.hub-proj-name').forEach(fixColor);
    // 运行 chip 里的项目名
    document.querySelectorAll('.hub-run-chip [data-hub-proj]').forEach(fixColor);
    // 顶部标题里的项目名
    document.querySelectorAll('[data-hub-proj="1"]').forEach(fixColor);
  }
  
  // 首次执行
  setTimeout(fixAll, 1000);
  setTimeout(fixAll, 3000);
  
  // 持续监听 DOM 变化
  const observer = new MutationObserver(function(mutations) {
    let needsFix = false;
    for (const m of mutations) {
      if (m.type === 'childList' || m.type === 'characterData') {
        needsFix = true;
        break;
      }
    }
    if (needsFix) requestAnimationFrame(fixAll);
  });
  
  observer.observe(document.body, { childList: true, subtree: true, characterData: true });
  
  console.log('[hue-fix] Runtime color fix installed');
})();