(() => {
  'use strict';

  if (window.__aResearchReportActionsInitialized) return;
  window.__aResearchReportActionsInitialized = true;

  const codePattern = /(?:^|\D)((?:0|2|3|4|6|8|9)\d{5})(?!\d)/;
  const invalidNamePattern = /指数|板块|基金|ETF|报告|数据|排名|代码|名称/iu;
  const buttonsByCode = new Map();
  const nameToCode = new Map();
  const candidates = [];

  function normalizeName(value, code = '') {
    return String(value || '')
      .replace(code, '')
      .replace(/[（）()]/g, ' ')
      .replace(/加入自选|已在自选|加入中|加入失败/g, '')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function validCandidate(code, name) {
    return /^\d{6}$/.test(code) && name.length >= 2 && name.length <= 24 && !invalidNamePattern.test(name);
  }

  function addCandidate(container, code, name, target) {
    if (!container || container.dataset.reportWatchlistEnhanced === 'true') return;
    const normalizedName = normalizeName(name, code);
    if (!validCandidate(code, normalizedName)) return;
    container.dataset.reportWatchlistEnhanced = 'true';
    candidates.push({ container, code, name: normalizedName, target: target || container });
    nameToCode.set(normalizedName, code);
  }

  function candidateFromRow(row, allowNameLookup = false) {
    const cells = [...row.cells];
    // 优先使用后端渲染时显式标注的 data-stock-code / data-stock-name（最可靠）
    let code = row.dataset.stockCode || '';
    let name = row.dataset.stockName || '';
    let nameElement = null;
    if (code && name) {
      // 显式标注：按钮只放在“领涨股/名称”那一列，避免插在板块名旁边
      nameElement = row.querySelector('[data-stock-name]') || cells[cells.length - 1];
    } else {
      // 启发式回退：找纯代码单元格，再取其右侧单元格作为名称
      const codeCell = cells.find(cell => /^(?:0|2|3|4|6|8|9)\d{5}$/.test(cell.textContent.trim()));
      const match = row.textContent.match(codePattern);
      code = code || codeCell?.textContent.trim() || (match ? match[1] : '');
      nameElement = row.querySelector('strong');
      name = nameElement?.textContent || '';
      if (!code && allowNameLookup) code = nameToCode.get(normalizeName(name)) || '';
      if (!name && code) {
        const codeIndex = cells.findIndex(cell => cell.textContent.includes(code));
        const nameCell = codeIndex >= 0 ? cells[codeIndex + 1] : null;
        name = nameCell?.textContent || '';
        nameElement = nameCell;
      }
    }
    const target = nameElement?.closest('td') || nameElement || cells[0] || row;
    addCandidate(row, code, name, target);
  }

  function discoverCandidates() {
    document.querySelectorAll('tr').forEach(row => candidateFromRow(row));

    document.querySelectorAll('.card').forEach(card => {
      const directCode = card.querySelector(':scope > .code');
      const directName = card.querySelector(':scope > h4');
      const match = directCode?.textContent.match(codePattern);
      if (match && directName) addCandidate(card, match[1], directName.textContent, directName);
    });

    document.querySelectorAll('li').forEach(item => {
      const match = item.textContent.match(codePattern);
      const nameElement = item.querySelector('strong');
      if (match && nameElement) addCandidate(item, match[1], nameElement.textContent, item);
    });

    const deepMatch = location.pathname.match(/\/deep_(\d{6})\.html$/i);
    const heading = document.querySelector('.header h1');
    if (deepMatch && heading) {
      const name = heading.textContent.match(/^(.+?)\s*[（(]\d{6}[）)]/)?.[1] || '';
      addCandidate(heading, deepMatch[1], name, heading);
    }

    // 注意：不再对 tr 做第二次 nameLookup 扫描（会造成每只股票两个按钮）。
    // td/li 的名称反查只在确实存在 name->code 映射时补充，且 addCandidate 会去重。
    document.querySelectorAll('td, li').forEach(element => {
      if (element.closest('[data-report-watchlist-enhanced="true"]')) return;
      if (element.querySelector('.report-watchlist-button')) return;
      const name = normalizeName(element.textContent);
      const code = nameToCode.get(name);
      if (code) addCandidate(element, code, name, element);
    });
  }

  function installStyles() {
    const style = document.createElement('style');
    style.textContent = `
      .report-watchlist-button {
        display: inline-flex; align-items: center; min-height: 28px; margin-left: 8px;
        padding: 3px 9px; border: 1px solid var(--blue, #2563eb); border-radius: 4px;
        color: var(--blue, #2563eb); background: var(--blue-bg, #eff6ff);
        font: inherit; font-size: 12px; font-weight: 500; cursor: pointer; vertical-align: middle;
      }
      .report-watchlist-button:hover:not(:disabled) { filter: brightness(0.97); }
      .report-watchlist-button:disabled { color: var(--text2, #6b7280); border-color: var(--border, #d1d5db); background: var(--gray-bg, #f3f4f6); cursor: default; }
      .report-watchlist-toast {
        position: fixed; right: 16px; bottom: 16px; z-index: 1000; max-width: min(360px, calc(100% - 32px));
        padding: 10px 14px; border-radius: 6px; color: #fff; background: #111827; font-size: 13px;
        box-shadow: 0 8px 24px rgba(0,0,0,.18);
      }
      .report-watchlist-toast.error { background: #b42318; }
      @media (max-width: 640px) { .report-watchlist-button { margin-top: 5px; } }
    `;
    document.head.appendChild(style);
  }

  function showToast(message, error = false) {
    let toast = document.querySelector('.report-watchlist-toast');
    if (!toast) {
      toast = document.createElement('div');
      toast.className = 'report-watchlist-toast';
      toast.setAttribute('role', 'status');
      toast.setAttribute('aria-live', 'polite');
      document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.toggle('error', error);
    toast.hidden = false;
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => { toast.hidden = true; }, 3200);
  }

  function setCodeState(code, text, disabled) {
    for (const button of buttonsByCode.get(code) || []) {
      button.textContent = text;
      button.disabled = disabled;
    }
  }

  async function addToWatchlist(candidate) {
    setCodeState(candidate.code, '加入中...', true);
    try {
      const response = await fetch('/api/watchlist/stocks/quick-add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: candidate.code, name: candidate.name, report: location.pathname }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      setCodeState(candidate.code, '已在自选', true);
      showToast(result.added
        ? `${candidate.name}已加入“${result.sector}”`
        : `${candidate.name}已在“${result.sector}”中`);
      if ('BroadcastChannel' in window) {
        const channel = new BroadcastChannel('a-research-watchlist');
        channel.postMessage({ type: 'updated', code: candidate.code });
        channel.close();
      }
    } catch (error) {
      setCodeState(candidate.code, '加入自选', false);
      showToast(`加入失败：${error.message}`, true);
    }
  }

  async function initialize() {
    installStyles();
    discoverCandidates();
    if (!candidates.length) return;

    let existing = new Set();
    try {
      const response = await fetch('/api/watchlist');
      const watchlist = await response.json();
      existing = new Set((watchlist.sector_list || []).flatMap(sector => sector.stocks.map(stock => stock.code)));
    } catch {
      existing = new Set();
    }

    for (const candidate of candidates) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'report-watchlist-button';
      button.dataset.watchlistCode = candidate.code;
      button.setAttribute('aria-label', `加入自选 ${candidate.name}`);
      const group = buttonsByCode.get(candidate.code) || [];
      group.push(button);
      buttonsByCode.set(candidate.code, group);
      candidate.target.appendChild(button);
      if (existing.has(candidate.code)) {
        button.textContent = '已在自选';
        button.disabled = true;
      } else {
        button.textContent = '加入自选';
        button.addEventListener('click', () => addToWatchlist(candidate));
      }
    }
  }

  initialize();
})();
