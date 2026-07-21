/* ============================================
   A股研究台 · 前端逻辑（重构版）
   ============================================ */

const state = {
  status: null,
  watchlist: null,
  diagnostics: null,
  activeTab: 'overview',
  selectedSector: 'all',
  selectedCodes: new Set(),
  activeJob: null,
  pollTimer: null,
  toastTimer: null,
  indices: null,
};

const reportLabels = {
  daily_review: '盘后复盘',
  sector_recommend: '板块观察',
  quant_validation: '股票池筛选',
  theme_hbm: 'HBM 静态资料',
};
const reportBasis = {
  daily_review: '公开指数/个股行情 + 股票池',
  sector_recommend: '东方财富板块行情与资金字段',
  quant_validation: '行情 + K线技术指标 + 资金流 + 估值',
  theme_hbm: '静态主题配置（非实时）',
};
const activeStatuses = new Set(['starting', 'running']);
const statusLabels = { starting: '正在启动', running: '运行中', done: '已完成', failed: '失败', cancelled: '已停止', timed_out: '已超时' };

const el = id => document.getElementById(id);
const dom = {
  today: el('today'), globalJobButton: el('globalJobButton'), globalJobDot: el('globalJobDot'), globalJobText: el('globalJobText'),
  navStockCount: el('navStockCount'), navReportCount: el('navReportCount'),
  stockCount: el('stockCount'), sectorCount: el('sectorCount'), reportCount: el('reportCount'), integrityValue: el('integrityValue'),
  indexStrip: el('indexStrip'), recentReports: el('recentReports'),
  poolSectorFilter: el('poolSectorFilter'), poolSearch: el('poolSearch'), poolRows: el('poolRows'), poolEmpty: el('poolEmpty'),
  clearWatchlistButton: el('clearWatchlistButton'), addStockButton: el('addStockButton'), editSectorButton: el('editSectorButton'), deleteSectorButton: el('deleteSectorButton'),
  screenSector: el('screenSector'), screenSearch: el('screenSearch'), screenRows: el('screenRows'), selectedCount: el('selectedCount'), selectionSummary: el('selectionSummary'),
  runSelectionButton: el('runSelectionButton'), analyzeSelectedButton: el('analyzeSelectedButton'), sectorType: el('sectorType'),
  analysisCode: el('analysisCode'), analysisContext: el('analysisContext'), analysisLookup: el('analysisLookup'), poolCodes: el('poolCodes'), deepReports: el('deepReports'),
  jobStatus: el('jobStatus'), jobStep: el('jobStep'), jobProgress: el('jobProgress'), jobElapsed: el('jobElapsed'), jobLog: el('jobLog'), progressBar: el('progressBar'), cancelJob: el('cancelJob'),
  reportSearch: el('reportSearch'), reportSummary: el('reportSummary'), reportRows: el('reportRows'),
  diagnosticTime: el('diagnosticTime'), diagnosticChecks: el('diagnosticChecks'), validationIssues: el('validationIssues'),
  sectorDialog: el('sectorDialog'), sectorForm: el('sectorForm'), sectorDialogTitle: el('sectorDialogTitle'), sectorOriginalName: el('sectorOriginalName'), sectorName: el('sectorName'), sectorDescription: el('sectorDescription'), sectorError: el('sectorError'),
  stockDialog: el('stockDialog'), stockForm: el('stockForm'), stockDialogTitle: el('stockDialogTitle'), stockOriginalCode: el('stockOriginalCode'), stockCode: el('stockCode'), stockName: el('stockName'), stockSector: el('stockSector'), stockTag: el('stockTag'), stockError: el('stockError'),
  deleteSectorDialog: el('deleteSectorDialog'), deleteSectorForm: el('deleteSectorForm'), deleteSectorMessage: el('deleteSectorMessage'), moveTargetSector: el('moveTargetSector'), deleteSectorError: el('deleteSectorError'), confirmDeleteSectorButton: el('confirmDeleteSectorButton'),
  clearWatchlistDialog: el('clearWatchlistDialog'), clearWatchlistForm: el('clearWatchlistForm'), clearWatchlistMessage: el('clearWatchlistMessage'), clearWatchlistError: el('clearWatchlistError'), confirmClearWatchlistButton: el('confirmClearWatchlistButton'),
  toast: el('toast'),
};

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
}

async function api(path, options = {}) {
  const request = { ...options, headers: { ...(options.headers || {}) } };
  if (request.body && typeof request.body !== 'string') {
    request.headers['Content-Type'] = 'application/json';
    request.body = JSON.stringify(request.body);
  }
  const response = await fetch(path, request);
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { error: text || `HTTP ${response.status}` }; }
  if (!response.ok) {
    const error = new Error(data.error || `HTTP ${response.status}`);
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

function showToast(message, type = 'info') {
  clearTimeout(state.toastTimer);
  dom.toast.textContent = message;
  dom.toast.className = `toast ${type === 'error' ? 'error' : type === 'success' ? 'success' : ''}`;
  dom.toast.classList.remove('hidden');
  state.toastTimer = setTimeout(() => dom.toast.classList.add('hidden'), 3400);
}

function flattenStocks() {
  return (state.watchlist?.sector_list || []).flatMap(sector => sector.stocks.map(stock => ({ ...stock, sector: sector.name })));
}

function reportLabel(name) {
  return reportLabels[name] || (name.startsWith('deep_') ? `个股深度 ${name.slice(5)}` : name);
}
function basisLabel(name) {
  return reportBasis[name] || (name.startsWith('deep_') ? '实时行情 + 多周期K线 + 资金流' : '本地生成报告');
}
function reportTypeName(name) {
  if (name.startsWith('deep_')) return '个股深度';
  return reportLabels[name] || name;
}

/* ========== 标签页切换 ========== */
function activateTab(name, updateHash = true) {
  if (!document.querySelector(`[data-tab="${name}"]`)) name = 'overview';
  state.activeTab = name;
  document.querySelectorAll('[data-tab]').forEach(btn => btn.classList.toggle('active', btn.dataset.tab === name));
  document.querySelectorAll('.tab-panel').forEach(panel => {
    const active = panel.id === `tab-${name}`;
    panel.classList.toggle('hidden', !active);
  });
  if (updateHash) history.replaceState(null, '', `#${name}`);
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

/* ========== 总览渲染 ========== */
function changeClass(v) {
  if (v == null) return 'flat';
  return v > 0 ? 'up' : v < 0 ? 'down' : 'flat';
}
function fmtPct(v, digits = 2) {
  if (v == null) return '--';
  return `${v > 0 ? '+' : ''}${Number(v).toFixed(digits)}%`;
}

function renderOverview() {
  const pool = state.watchlist || {};
  const validation = pool.validation || {};
  dom.stockCount.textContent = pool.stocks ?? 0;
  dom.sectorCount.textContent = pool.sectors ?? 0;
  dom.reportCount.textContent = state.status?.reports?.length ?? 0;
  dom.navStockCount.textContent = pool.stocks ?? 0;
  dom.navReportCount.textContent = state.status?.reports?.length ?? 0;

  const ready = validation.status === 'READY';
  dom.integrityValue.textContent = ready ? '通过' : '异常';
  dom.integrityValue.style.color = ready ? 'var(--success)' : 'var(--danger)';

  document.querySelectorAll('[data-action="quant"]').forEach(btn => {
    btn.disabled = !pool.stocks || Boolean(state.activeJob);
  });

  const reports = (state.status?.reports || []).slice(0, 5);
  dom.recentReports.innerHTML = reports.length
    ? reports.map(r => `
      <div class="compact-item">
        <span class="date">${escapeHtml(r.date)}</span>
        <a href="${escapeHtml(r.url)}" target="_blank" rel="noopener">${escapeHtml(reportLabel(r.name))}</a>
        <span class="size">${escapeHtml(r.size_kb)} KB</span>
      </div>`).join('')
    : '<div class="empty"><p>暂无报告</p></div>';
}

/* ========== 指数行情条（新增功能） ========== */
async function loadIndices() {
  try {
    const data = await api('/api/indices');
    if (!data?.indices?.length) return;
    state.indices = data.indices;
    dom.indexStrip.innerHTML = data.indices.map(idx => {
      const cls = changeClass(idx.change_pct);
      return `
        <div class="index-item">
          <div class="name">${escapeHtml(idx.name)}</div>
          <div class="price ${cls}">${idx.price != null ? Number(idx.price).toFixed(2) : '--'}</div>
          <div class="chg ${cls}">${fmtPct(idx.change_pct)}</div>
        </div>`;
    }).join('');
  } catch {
    /* 指数条加载失败不影响主流程 */
  }
}

/* ========== 股票池 ========== */
function renderPoolSelectors() {
  const sectors = state.watchlist?.sector_list || [];
  if (state.selectedSector !== 'all' && !sectors.some(s => s.name === state.selectedSector)) state.selectedSector = 'all';

  const options = sectors.map(s => `<option value="${escapeHtml(s.name)}">${escapeHtml(s.name)} (${s.count})</option>`).join('');

  // 股票池页筛选器
  const poolVal = dom.poolSectorFilter.value || 'all';
  dom.poolSectorFilter.innerHTML = `<option value="all">全部板块 (${state.watchlist?.stocks || 0})</option>${options}`;
  dom.poolSectorFilter.value = sectors.some(s => s.name === poolVal) ? poolVal : (state.selectedSector !== 'all' ? state.selectedSector : 'all');
  state.selectedSector = dom.poolSectorFilter.value;

  // 筛选页
  const screenVal = dom.screenSector.value || 'all';
  dom.screenSector.innerHTML = `<option value="all">全部板块 (${state.watchlist?.stocks || 0})</option>${options}`;
  dom.screenSector.value = sectors.some(s => s.name === screenVal) ? screenVal : 'all';

  // 新增股票对话框
  dom.stockSector.innerHTML = options;
  // 个股分析 datalist
  dom.poolCodes.innerHTML = flattenStocks().map(s => `<option value="${s.code}">${escapeHtml(s.name)} · ${escapeHtml(s.sector)}</option>`).join('');
}

function visiblePoolStocks() {
  const query = dom.poolSearch.value.trim().toLowerCase();
  return flattenStocks().filter(s =>
    (state.selectedSector === 'all' || s.sector === state.selectedSector) &&
    (!query || `${s.code} ${s.name} ${s.tag} ${s.sector}`.toLowerCase().includes(query)));
}

function renderPoolTable() {
  const stocks = visiblePoolStocks();
  dom.poolRows.innerHTML = stocks.map(s => `
    <tr>
      <td><span class="code-text">${s.code}</span></td>
      <td><strong>${escapeHtml(s.name)}</strong></td>
      <td>${escapeHtml(s.sector)}</td>
      <td>${s.tag ? `<span class="tag warning">${escapeHtml(s.tag)}</span>` : '<span class="muted">-</span>'}</td>
      <td class="text-right">
        <button class="btn sm ghost" data-stock-action="analyze" data-code="${s.code}">分析</button>
        <button class="btn sm ghost" data-stock-action="edit" data-code="${s.code}">编辑</button>
        <button class="btn sm ghost" data-stock-action="delete" data-code="${s.code}" style="color:var(--danger)">删除</button>
      </td>
    </tr>`).join('');
  dom.poolEmpty.classList.toggle('hidden', stocks.length > 0);

  // 编辑/删除板块按钮仅在选择具体板块时可用
  const sector = (state.watchlist?.sector_list || []).find(s => s.name === state.selectedSector);
  dom.editSectorButton.disabled = !sector;
  dom.deleteSectorButton.disabled = !sector;
}

function renderPool() {
  const pool = state.watchlist || {};
  dom.clearWatchlistButton.disabled = !pool.stocks && !pool.sectors;
  dom.addStockButton.disabled = !pool.sectors;
  renderPoolSelectors();
  renderPoolTable();
}

/* ========== 选股筛选 ========== */
function visibleScreenStocks() {
  const sector = dom.screenSector.value || 'all';
  const query = dom.screenSearch.value.trim().toLowerCase();
  return flattenStocks().filter(s =>
    (sector === 'all' || s.sector === sector) &&
    (!query || `${s.code} ${s.name} ${s.sector}`.toLowerCase().includes(query)));
}

function renderScreener() {
  const validCodes = new Set(flattenStocks().map(s => s.code));
  state.selectedCodes = new Set([...state.selectedCodes].filter(c => validCodes.has(c)));
  const stocks = visibleScreenStocks();
  dom.screenRows.innerHTML = stocks.map(s => `
    <tr>
      <td style="text-align:center"><input type="checkbox" data-screen-code="${s.code}" ${state.selectedCodes.has(s.code) ? 'checked' : ''} aria-label="选择 ${escapeHtml(s.name)}"></td>
      <td><span class="code-text">${s.code}</span></td>
      <td><strong>${escapeHtml(s.name)}</strong></td>
      <td>${escapeHtml(s.sector)}</td>
      <td>${s.tag ? `<span class="tag warning">${escapeHtml(s.tag)}</span>` : '<span class="muted">-</span>'}</td>
    </tr>`).join('');
  const count = state.selectedCodes.size;
  dom.selectedCount.textContent = count;
  dom.selectionSummary.textContent = count
    ? `已选择 ${count} 只：${[...state.selectedCodes].slice(0, 6).join('、')}${count > 6 ? '…' : ''}`
    : '尚未选择股票';
  dom.runSelectionButton.disabled = count === 0 || Boolean(state.activeJob);
  dom.analyzeSelectedButton.disabled = count !== 1;
}

/* ========== 个股分析 ========== */
function renderAnalysis() {
  const code = dom.analysisCode.value.trim();
  const stock = flattenStocks().find(s => s.code === code);
  dom.analysisContext.textContent = stock
    ? `${stock.name} · ${stock.sector}${stock.tag ? ` · ${stock.tag}` : ''}`
    : '输入代码，或从股票池行操作进入';
  const reports = (state.status?.reports || []).filter(r => r.name.startsWith('deep_')).slice(0, 8);
  dom.deepReports.innerHTML = reports.length
    ? reports.map(r => `
      <div class="compact-item">
        <span class="date">${escapeHtml(r.date)}</span>
        <a href="${escapeHtml(r.url)}" target="_blank" rel="noopener">${escapeHtml(reportLabel(r.name))}</a>
        <span class="size">${escapeHtml(r.updated_at)}</span>
      </div>`).join('')
    : '<div class="empty"><p>暂无个股报告</p></div>';
}

/* ========== 报告列表 ========== */
function renderReports() {
  const query = dom.reportSearch.value.trim().toLowerCase();
  const reports = (state.status?.reports || []).filter(r =>
    `${r.date} ${r.name} ${reportLabel(r.name)}`.toLowerCase().includes(query));
  dom.reportSummary.textContent = `${reports.length} 个文件`;
  dom.reportRows.innerHTML = reports.length
    ? reports.map(r => `
      <tr>
        <td class="muted">${escapeHtml(r.date)}</td>
        <td><a href="${escapeHtml(r.url)}" target="_blank" rel="noopener"><strong>${escapeHtml(reportLabel(r.name))}</strong></a></td>
        <td class="muted small">${escapeHtml(basisLabel(r.name))}</td>
        <td class="muted small">${escapeHtml(r.updated_at)}</td>
        <td class="num muted small">${escapeHtml(r.size_kb)} KB</td>
        <td class="text-right">
          <button class="btn sm ghost" style="color:var(--danger)" data-delete-report="${escapeHtml(r.date)}/${escapeHtml(r.name)}" title="删除该报告文件">删除</button>
        </td>
      </tr>`).join('')
    : '<tr><td colspan="6" style="text-align:center;padding:32px" class="muted">没有匹配的报告</td></tr>';
}

async function deleteReport(dateAndName) {
  if (!confirm(`确认删除报告 ${dateAndName}.html？此操作会把文件移到 .trash 目录。`)) return;
  try {
    const slash = dateAndName.indexOf('/');
    const date = dateAndName.slice(0, slash);
    const name = dateAndName.slice(slash + 1);
    const result = await api(`/api/reports/${encodeURIComponent(date)}/${encodeURIComponent(name)}`, { method: 'DELETE' });
    if (state.status) state.status.reports = result.reports;
    renderReports();
    renderOverview();
    showToast(`已删除 ${result.deleted}`, 'success');
  } catch (error) {
    showToast(`删除失败：${error.message}`, 'error');
  }
}

/* ========== 系统校验 ========== */
function renderDiagnostics() {
  const d = state.diagnostics;
  if (!d) return;
  dom.diagnosticTime.textContent = `校验时间：${d.checked_at}`;
  dom.diagnosticChecks.innerHTML = d.checks.map(c => `
    <tr>
      <td><strong>${escapeHtml(c.name)}</strong></td>
      <td>${c.status === 'READY'
        ? '<span class="tag success">通过</span>'
        : '<span class="tag danger">异常</span>'}</td>
      <td class="muted small">${escapeHtml(c.detail)}</td>
    </tr>`).join('');
  const v = d.watchlist_validation || { errors: [], warnings: [] };
  const issues = [
    ...v.errors.map(m => ({ type: 'error', message: m })),
    ...v.warnings.map(m => ({ type: 'warning', message: m })),
  ];
  dom.validationIssues.innerHTML = issues.length
    ? issues.map(i => `
      <div class="flex" style="padding:10px 14px;margin-bottom:6px;border-radius:var(--r-sm);background:${i.type === 'error' ? 'var(--danger-bg)' : 'var(--warning-bg)'}">
        <span class="tag ${i.type === 'error' ? 'danger' : 'warning'}">${i.type === 'error' ? '错误' : '警告'}</span>
        <span class="small">${escapeHtml(i.message)}</span>
      </div>`).join('')
    : '<div class="empty"><p>未发现股票池一致性问题</p></div>';
}

/* ========== 任务管理 ========== */
function duration(seconds) {
  const v = Math.max(0, Math.floor(seconds || 0));
  return `${Math.floor(v / 60)}:${String(v % 60).padStart(2, '0')}`;
}

function setRunDisabled(disabled) {
  document.querySelectorAll('.run-trigger').forEach(btn => { btn.disabled = disabled; });
  if (!disabled && !state.watchlist?.stocks) {
    document.querySelectorAll('[data-action="quant"]').forEach(btn => { btn.disabled = true; });
  }
  renderScreener();
}

function renderJob(job) {
  if (!job) return;
  const active = activeStatuses.has(job.status);
  const progress = Math.max(0, Math.min(100, Number(job.progress) || 0));
  const label = active && job.cancel_requested ? '正在停止' : (statusLabels[job.status] || job.status || '未知');

  dom.jobStatus.textContent = label;
  dom.jobStatus.className = `status-pill ${active ? 'running' : (job.status || 'idle')}`;
  dom.jobStep.textContent = job.current_step || '正在处理...';
  dom.progressBar.classList.toggle('indeterminate', active && progress === 0);
  dom.progressBar.style.width = active && progress === 0 ? '' : `${progress}%`;
  dom.jobProgress.textContent = `${progress}%`;
  const end = job.finished_at || Date.now() / 1000;
  dom.jobElapsed.textContent = `已运行 ${duration(end - (job.started_at || job.created_at || end))}`;
  dom.jobLog.textContent = job.log || job.current_step || '';
  dom.jobLog.scrollTop = dom.jobLog.scrollHeight;
  dom.cancelJob.disabled = !active || Boolean(job.cancel_requested);

  // 侧边栏任务指示
  dom.globalJobDot.className = `dot ${active ? 'running' : (job.status === 'done' ? 'done' : (job.status === 'failed' || job.status === 'cancelled' || job.status === 'timed_out' ? 'failed' : 'idle'))}`;
  dom.globalJobText.textContent = active ? `${label} ${progress}%` : label;

  setRunDisabled(active);
}

function schedulePoll(delay = 700) {
  clearTimeout(state.pollTimer);
  state.pollTimer = setTimeout(pollJob, delay);
}

async function pollJob() {
  if (!state.activeJob) return;
  try {
    const job = await api(`/api/jobs/${state.activeJob}`);
    renderJob(job);
    if (activeStatuses.has(job.status)) return schedulePoll();
    state.activeJob = null;
    await refreshStatus();
  } catch (error) {
    dom.jobStep.textContent = `状态更新失败：${error.message}`;
    schedulePoll(1500);
  }
}

async function startJob(payload) {
  if (state.activeJob) {
    activateTab('reports');
    showToast('已有任务正在运行', 'error');
    return;
  }
  activateTab('reports');
  renderJob({ status: 'starting', progress: 0, current_step: '正在创建任务...', log: '正在创建任务...', created_at: Date.now() / 1000 });
  try {
    const job = await api('/api/run', { method: 'POST', body: payload });
    state.activeJob = job.id;
    renderJob(job);
    schedulePoll(0);
  } catch (error) {
    if (error.status === 409 && error.data?.job_id) {
      state.activeJob = error.data.job_id;
      schedulePoll(0);
      return;
    }
    renderJob({ status: 'failed', current_step: error.message, log: error.message, created_at: Date.now() / 1000, finished_at: Date.now() / 1000 });
    showToast(error.message, 'error');
  }
}

async function cancelCurrentJob() {
  if (!state.activeJob) return;
  dom.cancelJob.disabled = true;
  dom.jobStep.textContent = '正在停止任务...';
  try {
    const job = await api(`/api/jobs/${state.activeJob}/cancel`, { method: 'POST' });
    renderJob(job);
    schedulePoll(150);
  } catch (error) {
    showToast(error.message, 'error');
    dom.cancelJob.disabled = false;
  }
}

/* ========== 数据加载 ========== */
async function refreshStatus() {
  state.status = await api('/api/status');
  state.watchlist = state.status.watchlist;
  dom.today.textContent = state.status.date;
  renderOverview();
  renderPool();
  renderScreener();
  renderAnalysis();
  renderReports();
  if (!state.activeJob) {
    const jobs = state.status.jobs || [];
    const live = [...jobs].reverse().find(j => activeStatuses.has(j.status));
    const latest = jobs.length ? jobs[jobs.length - 1] : null;
    if (live) {
      state.activeJob = live.id;
      renderJob(live);
      schedulePoll(200);
    } else if (latest) {
      renderJob(latest);
    } else {
      setRunDisabled(false);
    }
  }
}

async function refreshDiagnostics() {
  state.diagnostics = await api('/api/diagnostics');
  renderDiagnostics();
  renderOverview();
}

async function refreshAll() {
  try {
    await Promise.all([refreshStatus(), refreshDiagnostics(), loadIndices()]);
  } catch (error) {
    showToast(`加载失败：${error.message}`, 'error');
  }
}

/* ========== 对话框 ========== */
function openSectorDialog(mode = 'add') {
  const sector = (state.watchlist?.sector_list || []).find(s => s.name === state.selectedSector);
  dom.sectorForm.reset();
  dom.sectorError.textContent = '';
  if (mode === 'edit' && sector) {
    dom.sectorDialogTitle.textContent = '编辑板块';
    dom.sectorOriginalName.value = sector.name;
    dom.sectorName.value = sector.name;
    dom.sectorDescription.value = sector.description || '';
  } else {
    dom.sectorDialogTitle.textContent = '新增板块';
    dom.sectorOriginalName.value = '';
  }
  dom.sectorDialog.showModal();
}

function stockByCode(code) {
  return flattenStocks().find(s => s.code === code);
}

function openStockDialog(code = '') {
  const stock = stockByCode(code);
  dom.stockForm.reset();
  dom.stockError.textContent = '';
  renderPoolSelectors();
  if (stock) {
    dom.stockDialogTitle.textContent = '编辑股票';
    dom.stockOriginalCode.value = stock.code;
    dom.stockCode.value = stock.code;
    dom.stockCode.readOnly = true;
    dom.stockName.value = stock.name;
    dom.stockSector.value = stock.sector;
    dom.stockTag.value = stock.tag || '';
  } else {
    dom.stockDialogTitle.textContent = '新增股票';
    dom.stockOriginalCode.value = '';
    dom.stockCode.readOnly = false;
    if (state.selectedSector !== 'all') dom.stockSector.value = state.selectedSector;
  }
  dom.stockDialog.showModal();
}

async function lookupStock(code, target = 'dialog') {
  const normalized = String(code || '').trim();
  if (!/^\d{6}$/.test(normalized)) throw new Error('请输入 6 位股票代码');
  const result = await api(`/api/stocks/lookup?code=${encodeURIComponent(normalized)}`);
  if (target === 'dialog') {
    dom.stockName.value = result.name;
    dom.stockError.textContent = `已查询：${result.name}${result.price != null ? ` · ${result.price}` : ''}`;
  } else {
    dom.analysisLookup.classList.remove('hidden');
    const cls = changeClass(result.change_pct);
    dom.analysisLookup.innerHTML = `
      <strong>${escapeHtml(result.name)} (${result.code})</strong>
      · 现价 <strong>${escapeHtml(result.price ?? '-')}</strong>
      · 涨跌 <span class="${cls}">${fmtPct(result.change_pct)}</span>
      · 来源 ${escapeHtml(result.source || '-')}`;
  }
  return result;
}

async function saveSector(event) {
  event.preventDefault();
  dom.sectorError.textContent = '';
  const original = dom.sectorOriginalName.value;
  const payload = { name: dom.sectorName.value.trim(), description: dom.sectorDescription.value.trim() };
  try {
    const result = await api(original ? `/api/watchlist/sectors/${encodeURIComponent(original)}` : '/api/watchlist/sectors',
      { method: original ? 'PUT' : 'POST', body: payload });
    state.watchlist = result;
    state.status.watchlist = result;
    state.selectedSector = payload.name;
    dom.sectorDialog.close();
    renderOverview(); renderPool(); renderScreener();
    await refreshDiagnostics();
    showToast(original ? '板块已更新' : '板块已添加', 'success');
  } catch (error) { dom.sectorError.textContent = error.message; }
}

async function saveStock(event) {
  event.preventDefault();
  dom.stockError.textContent = '';
  const original = dom.stockOriginalCode.value;
  const payload = { code: dom.stockCode.value.trim(), name: dom.stockName.value.trim(), sector: dom.stockSector.value, tag: dom.stockTag.value.trim() };
  try {
    const result = await api(original ? `/api/watchlist/stocks/${original}` : '/api/watchlist/stocks',
      { method: original ? 'PUT' : 'POST', body: payload });
    state.watchlist = result;
    state.status.watchlist = result;
    dom.stockDialog.close();
    renderOverview(); renderPool(); renderScreener(); renderAnalysis();
    await refreshDiagnostics();
    showToast(original ? '股票已更新' : '股票已添加', 'success');
  } catch (error) { dom.stockError.textContent = error.message; }
}

async function removeStock(code) {
  const stock = stockByCode(code);
  if (!stock || !confirm(`确认从股票池删除 ${stock.name} (${code})？`)) return;
  try {
    const result = await api(`/api/watchlist/stocks/${code}`, { method: 'DELETE' });
    state.watchlist = result;
    state.status.watchlist = result;
    state.selectedCodes.delete(code);
    renderOverview(); renderPool(); renderScreener(); renderAnalysis();
    await refreshDiagnostics();
    showToast('股票已删除', 'success');
  } catch (error) { showToast(error.message, 'error'); }
}

function openClearWatchlistDialog() {
  const stocks = state.watchlist?.stocks || 0;
  const sectors = state.watchlist?.sectors || 0;
  if (!stocks && !sectors) {
    showToast('股票池已经是空的');
    return;
  }
  dom.clearWatchlistError.textContent = '';
  dom.clearWatchlistMessage.textContent = `将删除全部 ${stocks} 只股票和 ${sectors} 个板块。`;
  dom.confirmClearWatchlistButton.disabled = false;
  dom.clearWatchlistDialog.showModal();
}

async function clearWatchlist(event) {
  event.preventDefault();
  try {
    dom.confirmClearWatchlistButton.disabled = true;
    const result = await api('/api/watchlist', { method: 'DELETE' });
    state.watchlist = result;
    state.status.watchlist = result;
    state.selectedSector = 'all';
    state.selectedCodes.clear();
    dom.poolSearch.value = '';
    dom.screenSearch.value = '';
    dom.clearWatchlistDialog.close();
    renderOverview(); renderPool(); renderScreener(); renderAnalysis();
    await refreshDiagnostics();
    showToast('股票池已清空，原名单已备份', 'success');
  } catch (error) {
    dom.confirmClearWatchlistButton.disabled = false;
    dom.clearWatchlistError.textContent = error.message;
  }
}

function openDeleteSectorDialog() {
  const sector = (state.watchlist?.sector_list || []).find(s => s.name === state.selectedSector);
  if (!sector) return;
  dom.deleteSectorError.textContent = '';
  dom.deleteSectorMessage.textContent = sector.count
    ? `「${sector.name}」有 ${sector.count} 只股票，删除前必须选择迁移目标。`
    : `「${sector.name}」为空板块，可以直接删除。`;
  const targets = (state.watchlist.sector_list || []).filter(s => s.name !== sector.name);
  dom.moveTargetSector.innerHTML = sector.count
    ? targets.map(s => `<option value="${escapeHtml(s.name)}">${escapeHtml(s.name)}</option>`).join('')
    : '<option value="">无需迁移</option>';
  dom.moveTargetSector.disabled = sector.count === 0;
  const cannotDelete = sector.count > 0 && targets.length === 0;
  dom.confirmDeleteSectorButton.disabled = cannotDelete;
  dom.deleteSectorError.textContent = cannotDelete ? '这是唯一板块且仍有股票，请先新增另一个板块用于迁移。' : '';
  dom.deleteSectorDialog.showModal();
}

async function removeSector(event) {
  event.preventDefault();
  const name = state.selectedSector;
  try {
    const result = await api(`/api/watchlist/sectors/${encodeURIComponent(name)}`,
      { method: 'DELETE', body: { move_to: dom.moveTargetSector.disabled ? '' : dom.moveTargetSector.value } });
    state.watchlist = result;
    state.status.watchlist = result;
    state.selectedSector = 'all';
    dom.deleteSectorDialog.close();
    renderOverview(); renderPool(); renderScreener();
    await refreshDiagnostics();
    showToast('板块已删除', 'success');
  } catch (error) { dom.deleteSectorError.textContent = error.message; }
}

function analyzeCode(code) {
  dom.analysisCode.value = code;
  renderAnalysis();
  activateTab('analysis');
}

/* ========== 事件绑定 ========== */
document.querySelectorAll('[data-tab]').forEach(btn => btn.addEventListener('click', () => activateTab(btn.dataset.tab)));
document.querySelectorAll('[data-go]').forEach(el => el.addEventListener('click', () => activateTab(el.dataset.go)));
document.querySelectorAll('[data-close]').forEach(btn => btn.addEventListener('click', () => el(btn.dataset.close).close()));
document.querySelectorAll('[data-action]').forEach(btn => btn.addEventListener('click', () => startJob({ action: btn.dataset.action })));

dom.globalJobButton.addEventListener('click', () => activateTab('reports'));
el('addSectorButton').addEventListener('click', () => openSectorDialog());
dom.addStockButton.addEventListener('click', () => openStockDialog());
dom.clearWatchlistButton.addEventListener('click', openClearWatchlistDialog);
dom.editSectorButton.addEventListener('click', () => openSectorDialog('edit'));
dom.deleteSectorButton.addEventListener('click', openDeleteSectorDialog);

dom.poolSectorFilter.addEventListener('change', () => { state.selectedSector = dom.poolSectorFilter.value; renderPoolTable(); });
dom.poolSearch.addEventListener('input', renderPoolTable);
dom.poolRows.addEventListener('click', event => {
  const btn = event.target.closest('[data-stock-action]');
  if (!btn) return;
  const { stockAction, code } = btn.dataset;
  if (stockAction === 'analyze') analyzeCode(code);
  if (stockAction === 'edit') openStockDialog(code);
  if (stockAction === 'delete') removeStock(code);
});

dom.sectorForm.addEventListener('submit', saveSector);
dom.stockForm.addEventListener('submit', saveStock);
dom.deleteSectorForm.addEventListener('submit', removeSector);
dom.clearWatchlistForm.addEventListener('submit', clearWatchlist);

el('lookupStockButton').addEventListener('click', async () => {
  dom.stockError.textContent = '正在查询...';
  try { await lookupStock(dom.stockCode.value); } catch (error) { dom.stockError.textContent = error.message; }
});

dom.screenSector.addEventListener('change', renderScreener);
dom.screenSearch.addEventListener('input', renderScreener);
dom.screenRows.addEventListener('change', event => {
  const box = event.target.closest('[data-screen-code]');
  if (!box) return;
  box.checked ? state.selectedCodes.add(box.dataset.screenCode) : state.selectedCodes.delete(box.dataset.screenCode);
  renderScreener();
});
el('selectVisibleButton').addEventListener('click', () => { visibleScreenStocks().forEach(s => state.selectedCodes.add(s.code)); renderScreener(); });
el('clearSelectionButton').addEventListener('click', () => { state.selectedCodes.clear(); renderScreener(); });
dom.analyzeSelectedButton.addEventListener('click', () => { if (state.selectedCodes.size === 1) analyzeCode([...state.selectedCodes][0]); });
dom.runSelectionButton.addEventListener('click', () => startJob({ action: 'quant', codes: [...state.selectedCodes].join(',') }));
el('runSectorButton').addEventListener('click', () => startJob({ action: 'sector', sector_type: dom.sectorType.value }));

el('lookupAnalysisButton').addEventListener('click', async () => {
  dom.analysisLookup.classList.remove('hidden');
  dom.analysisLookup.textContent = '正在查询...';
  try { await lookupStock(dom.analysisCode.value, 'analysis'); } catch (error) { dom.analysisLookup.textContent = error.message; }
});
el('runAnalysisButton').addEventListener('click', () => {
  const profile = document.querySelector('input[name="profile"]:checked').value;
  startJob({ action: 'deep', code: dom.analysisCode.value, profile });
});
dom.analysisCode.addEventListener('input', renderAnalysis);
dom.analysisCode.addEventListener('keydown', event => { if (event.key === 'Enter') el('runAnalysisButton').click(); });

dom.cancelJob.addEventListener('click', cancelCurrentJob);
dom.reportSearch.addEventListener('input', renderReports);
dom.reportRows.addEventListener('click', event => {
  const btn = event.target.closest('[data-delete-report]');
  if (btn) deleteReport(btn.dataset.deleteReport);
});
el('refreshDiagnosticsButton').addEventListener('click', async () => {
  try { await refreshDiagnostics(); showToast('校验已完成', 'success'); } catch (error) { showToast(error.message, 'error'); }
});

/* ========== 初始化 ========== */
window.addEventListener('hashchange', () => activateTab(location.hash.slice(1) || 'overview', false));
if ('BroadcastChannel' in window) {
  const channel = new BroadcastChannel('a-research-watchlist');
  channel.addEventListener('message', event => {
    if (event.data?.type !== 'updated') return;
    refreshStatus();
    refreshDiagnostics();
  });
}
activateTab(location.hash.slice(1) || 'overview', false);
refreshAll();
// 指数行情 60 秒自动刷新
setInterval(loadIndices, 60000);
