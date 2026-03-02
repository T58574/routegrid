// logs.js — Log viewer with LLM analysis, fix suggestions, and error reports
'use strict';

const NexusLogs = (() => {
  let _currentDate = null;
  let _allEntries = [];
  let _lastAnalysis = null;

  // ─── RENDER ──────────────────────────────────────────────────────────────

  function render() {
    const today = new Date().toISOString().slice(0, 10);
    _currentDate = today;
    return `
      <div class="logs-page">
        <div class="logs-header">
          <h2 class="section-title">Логи</h2>
          <div class="logs-controls">
            <select id="logs-date-select" class="logs-date-select">
              <option value="${today}">${today}</option>
            </select>
            <select id="logs-level-filter" class="logs-level-filter">
              <option value="all">Все уровни</option>
              <option value="ERROR">ERROR</option>
              <option value="WARNING">WARNING</option>
              <option value="INFO">INFO</option>
              <option value="DEBUG">DEBUG</option>
            </select>
            <input id="logs-search" type="text" class="logs-search" placeholder="Поиск...">
            <button id="logs-refresh-btn" class="logs-btn-secondary">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/>
              </svg>
              Обновить
            </button>
          </div>
        </div>

        <!-- Analysis panel -->
        <div id="logs-analysis-panel" class="logs-analysis-panel hidden">
          <div class="logs-analysis-header">
            <span id="logs-analysis-severity" class="logs-severity-badge">—</span>
            <span id="logs-analysis-title" class="logs-analysis-title">—</span>
            <button id="logs-analysis-close" class="logs-analysis-close">&times;</button>
          </div>
          <p id="logs-analysis-explanation" class="logs-analysis-explanation"></p>
          <p id="logs-analysis-suggestion" class="logs-analysis-suggestion"></p>
          <div class="logs-analysis-actions">
            <button id="logs-fix-btn" class="logs-btn-primary">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>
              </svg>
              Исправить
            </button>
            <button id="logs-report-btn" class="logs-btn-secondary">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>
                <polyline points="14 2 14 8 20 8"/>
                <line x1="16" y1="13" x2="8" y2="13"/>
                <line x1="16" y1="17" x2="8" y2="17"/>
                <polyline points="10 9 9 9 8 9"/>
              </svg>
              Сформировать лог ошибки
            </button>
            <button id="logs-analyze-btn" class="logs-btn-secondary">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>
              </svg>
              Анализ LLM
            </button>
          </div>
        </div>

        <!-- Analyze trigger when no analysis yet -->
        <div id="logs-analyze-trigger" class="logs-analyze-trigger">
          <button id="logs-analyze-trigger-btn" class="logs-btn-primary">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>
            </svg>
            Анализировать ошибки
          </button>
          <button id="logs-report-trigger-btn" class="logs-btn-secondary">
            Сформировать лог ошибки
          </button>
        </div>

        <!-- Fix modal -->
        <div id="logs-fix-modal" class="logs-modal hidden">
          <div class="logs-modal-inner">
            <div class="logs-modal-header">
              <span>Предложение по исправлению</span>
              <button id="logs-fix-modal-close" class="logs-analysis-close">&times;</button>
            </div>
            <div id="logs-fix-content" class="logs-fix-content"></div>
            <div class="logs-modal-footer">
              <button id="logs-fix-copy" class="logs-btn-secondary">Копировать</button>
            </div>
          </div>
        </div>

        <!-- Report modal -->
        <div id="logs-report-modal" class="logs-modal hidden">
          <div class="logs-modal-inner">
            <div class="logs-modal-header">
              <span>Отчёт об ошибках</span>
              <button id="logs-report-modal-close" class="logs-analysis-close">&times;</button>
            </div>
            <div id="logs-report-content" class="logs-fix-content"></div>
            <div class="logs-modal-footer">
              <button id="logs-report-copy" class="logs-btn-secondary">Копировать</button>
            </div>
          </div>
        </div>

        <!-- Stats bar -->
        <div id="logs-stats" class="logs-stats"></div>

        <!-- Log entries -->
        <div id="logs-entries" class="logs-entries">
          <div class="logs-loading">Загрузка логов...</div>
        </div>
      </div>
    `;
  }

  // ─── INIT ─────────────────────────────────────────────────────────────────

  function init() {
    _loadDates();
    _loadLogs(_currentDate);
    _bindEvents();
  }

  function _bindEvents() {
    document.getElementById('logs-date-select')?.addEventListener('change', e => {
      _currentDate = e.target.value;
      _lastAnalysis = null;
      _hideAnalysis();
      _loadLogs(_currentDate);
    });

    document.getElementById('logs-level-filter')?.addEventListener('change', () => _applyFilters());
    document.getElementById('logs-search')?.addEventListener('input', () => _applyFilters());
    document.getElementById('logs-refresh-btn')?.addEventListener('click', () => _loadLogs(_currentDate));

    document.getElementById('logs-analyze-trigger-btn')?.addEventListener('click', _analyze);
    document.getElementById('logs-analyze-btn')?.addEventListener('click', _analyze);

    document.getElementById('logs-fix-btn')?.addEventListener('click', _requestFix);
    document.getElementById('logs-report-btn')?.addEventListener('click', _generateReport);
    document.getElementById('logs-report-trigger-btn')?.addEventListener('click', _generateReport);

    document.getElementById('logs-analysis-close')?.addEventListener('click', _hideAnalysis);
    document.getElementById('logs-fix-modal-close')?.addEventListener('click', () =>
      document.getElementById('logs-fix-modal').classList.add('hidden'));
    document.getElementById('logs-report-modal-close')?.addEventListener('click', () =>
      document.getElementById('logs-report-modal').classList.add('hidden'));

    document.getElementById('logs-fix-copy')?.addEventListener('click', () =>
      _copyText(document.getElementById('logs-fix-content')?.innerText || ''));
    document.getElementById('logs-report-copy')?.addEventListener('click', () =>
      _copyText(document.getElementById('logs-report-content')?.innerText || ''));
  }

  // ─── DATA LOADING ─────────────────────────────────────────────────────────

  async function _loadDates() {
    try {
      const data = await NexusAPI.get('/api/logs/dates');
      const select = document.getElementById('logs-date-select');
      if (!select || !data.dates) return;
      select.innerHTML = data.dates.map(d =>
        `<option value="${d}"${d === _currentDate ? ' selected' : ''}>${d}</option>`
      ).join('');
    } catch (e) {
      console.error('Failed to load log dates:', e);
    }
  }

  async function _loadLogs(date) {
    const container = document.getElementById('logs-entries');
    if (!container) return;
    container.innerHTML = '<div class="logs-loading">Загрузка...</div>';

    try {
      const data = await NexusAPI.get(`/api/logs/${date}`);
      _allEntries = data.entries || [];
      _renderStats(data);
      _applyFilters();
    } catch (e) {
      container.innerHTML = `<div class="logs-empty">Ошибка загрузки: ${e.message}</div>`;
    }
  }

  function _renderStats(data) {
    const statsEl = document.getElementById('logs-stats');
    if (!statsEl) return;
    const entries = data.entries || [];
    const counts = { ERROR: 0, CRITICAL: 0, WARNING: 0, INFO: 0 };
    entries.forEach(e => { if (e.level in counts) counts[e.level]++; });
    const errorCount = counts.ERROR + counts.CRITICAL;
    statsEl.innerHTML = `
      <span class="logs-stat">Всего: <b>${entries.length}</b></span>
      <span class="logs-stat error">Ошибок: <b>${errorCount}</b></span>
      <span class="logs-stat warning">Предупреждений: <b>${counts.WARNING}</b></span>
      <span class="logs-stat info">Info: <b>${counts.INFO}</b></span>
    `;
  }

  function _applyFilters() {
    const level = document.getElementById('logs-level-filter')?.value || 'all';
    const search = (document.getElementById('logs-search')?.value || '').toLowerCase();

    let entries = _allEntries;
    if (level !== 'all') entries = entries.filter(e => e.level === level);
    if (search) entries = entries.filter(e =>
      (e.msg || '').toLowerCase().includes(search) ||
      (e.name || '').toLowerCase().includes(search) ||
      (e.exc || '').toLowerCase().includes(search)
    );

    _renderEntries(entries);
  }

  function _renderEntries(entries) {
    const container = document.getElementById('logs-entries');
    if (!container) return;
    if (!entries.length) {
      container.innerHTML = '<div class="logs-empty">Записей не найдено</div>';
      return;
    }

    // Render last 500 entries max (performance)
    const visible = entries.slice(-500);
    container.innerHTML = visible.map(e => {
      const lvl = (e.level || 'INFO').toLowerCase();
      const time = e.ts ? e.ts.slice(11, 23) : '';
      const exc = e.exc
        ? `<pre class="logs-entry-exc">${_esc(e.exc.slice(0, 600))}${e.exc.length > 600 ? '\n...' : ''}</pre>`
        : '';
      return `
        <div class="logs-entry logs-entry-${lvl}">
          <span class="logs-entry-time">${_esc(time)}</span>
          <span class="logs-entry-level">${_esc(e.level || '')}</span>
          <span class="logs-entry-name">${_esc(e.name || '')}</span>
          <span class="logs-entry-msg">${_esc(e.msg || '')}</span>
          ${exc}
        </div>
      `;
    }).join('');

    // Scroll to bottom
    container.scrollTop = container.scrollHeight;
  }

  // ─── LLM ANALYSIS ─────────────────────────────────────────────────────────

  async function _analyze() {
    const btn = document.getElementById('logs-analyze-trigger-btn') ||
                document.getElementById('logs-analyze-btn');
    if (btn) { btn.disabled = true; btn.textContent = 'Анализирую...'; }

    try {
      const data = await NexusAPI.post('/api/logs/analyze', {});
      _lastAnalysis = data;
      _showAnalysis(data);
    } catch (e) {
      _showToast(`Ошибка анализа: ${e.message}`, 'error');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = 'Анализировать ошибки'; }
    }
  }

  function _showAnalysis(data) {
    const panel = document.getElementById('logs-analysis-panel');
    const trigger = document.getElementById('logs-analyze-trigger');
    if (!panel) return;

    document.getElementById('logs-analysis-title').textContent = data.title || '—';
    document.getElementById('logs-analysis-explanation').textContent = data.explanation || '';
    document.getElementById('logs-analysis-suggestion').textContent = data.suggestion
      ? `💡 ${data.suggestion}` : '';

    const badge = document.getElementById('logs-analysis-severity');
    const sev = (data.severity || 'info').toLowerCase();
    badge.textContent = sev.toUpperCase();
    badge.className = `logs-severity-badge logs-sev-${sev}`;

    panel.classList.remove('hidden');
    if (trigger) trigger.classList.add('hidden');
  }

  function _hideAnalysis() {
    document.getElementById('logs-analysis-panel')?.classList.add('hidden');
    document.getElementById('logs-analyze-trigger')?.classList.remove('hidden');
  }

  // ─── FIX SUGGESTION ───────────────────────────────────────────────────────

  async function _requestFix() {
    if (!_lastAnalysis) {
      _showToast('Сначала запусти анализ', 'warning');
      return;
    }
    const btn = document.getElementById('logs-fix-btn');
    if (btn) { btn.disabled = true; btn.textContent = 'Генерирую...'; }

    try {
      const data = await NexusAPI.post('/api/logs/fix', _lastAnalysis);
      const modal = document.getElementById('logs-fix-modal');
      const content = document.getElementById('logs-fix-content');
      if (content) {
        // Render markdown if available
        content.innerHTML = typeof marked !== 'undefined'
          ? DOMPurify.sanitize(marked.parse(data.fix || ''))
          : `<pre>${_esc(data.fix || '')}</pre>`;
      }
      if (modal) modal.classList.remove('hidden');
    } catch (e) {
      _showToast(`Ошибка: ${e.message}`, 'error');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = 'Исправить'; }
    }
  }

  // ─── ERROR REPORT ─────────────────────────────────────────────────────────

  async function _generateReport() {
    const btn = document.getElementById('logs-report-btn') ||
                document.getElementById('logs-report-trigger-btn');
    if (btn) { btn.disabled = true; btn.textContent = 'Генерирую...'; }

    try {
      const data = await NexusAPI.post(`/api/logs/report?date=${_currentDate}`, {});
      const modal = document.getElementById('logs-report-modal');
      const content = document.getElementById('logs-report-content');
      if (content) {
        content.innerHTML = typeof marked !== 'undefined'
          ? DOMPurify.sanitize(marked.parse(data.report || ''))
          : `<pre>${_esc(data.report || '')}</pre>`;
      }
      if (modal) modal.classList.remove('hidden');
    } catch (e) {
      _showToast(`Ошибка: ${e.message}`, 'error');
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = btn.id === 'logs-report-btn' ? 'Сформировать лог ошибки' : 'Сформировать лог ошибки';
      }
    }
  }

  // ─── UTILS ────────────────────────────────────────────────────────────────

  function _esc(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function _copyText(text) {
    navigator.clipboard.writeText(text).then(() => _showToast('Скопировано', 'success'));
  }

  function _showToast(msg, type = 'info') {
    if (window.NexusApp?.showToast) {
      window.NexusApp.showToast(msg, type);
    } else {
      console.log(`[Toast ${type}]`, msg);
    }
  }

  // ─── CSS ──────────────────────────────────────────────────────────────────

  function injectStyles() {
    if (document.getElementById('logs-styles')) return;
    const style = document.createElement('style');
    style.id = 'logs-styles';
    style.textContent = `
      .logs-page { display: flex; flex-direction: column; flex: 1; min-height: 0; padding: 0 16px 16px; gap: 12px; overflow: hidden; }
      .logs-header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding-top: 12px; }
      .logs-controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

      .logs-date-select, .logs-level-filter, .logs-search {
        background: var(--bg-input, #1e2228); color: var(--text-primary, #abb2bf);
        border: 1px solid var(--border-color, #3e4451); border-radius: 6px;
        padding: 5px 10px; font-size: 13px; outline: none;
      }
      .logs-search { width: 160px; }

      .logs-btn-primary, .logs-btn-secondary {
        display: inline-flex; align-items: center; gap: 6px;
        padding: 5px 12px; border-radius: 6px; font-size: 13px; cursor: pointer;
        border: 1px solid transparent; transition: opacity 0.15s;
      }
      .logs-btn-primary:disabled, .logs-btn-secondary:disabled { opacity: 0.5; cursor: not-allowed; }
      .logs-btn-primary { background: var(--accent-primary, #61afef); color: #1a1d23; border-color: var(--accent-primary, #61afef); }
      .logs-btn-secondary { background: transparent; color: var(--text-secondary, #7a8394); border-color: var(--border-color, #3e4451); }
      .logs-btn-primary:hover:not(:disabled) { opacity: 0.85; }
      .logs-btn-secondary:hover:not(:disabled) { background: var(--bg-hover, #2c313a); }

      /* Analysis panel */
      .logs-analysis-panel {
        background: var(--bg-secondary, #21252b); border: 1px solid var(--border-color, #3e4451);
        border-radius: 8px; padding: 12px 16px; display: flex; flex-direction: column; gap: 8px;
      }
      .logs-analysis-header { display: flex; align-items: center; gap: 10px; }
      .logs-analysis-title { font-weight: 600; font-size: 14px; flex: 1; }
      .logs-analysis-close { background: none; border: none; color: var(--text-muted, #5c6370); cursor: pointer; font-size: 18px; line-height: 1; padding: 0 4px; }
      .logs-analysis-explanation { margin: 0; font-size: 13px; color: var(--text-secondary, #7a8394); }
      .logs-analysis-suggestion { margin: 0; font-size: 13px; color: var(--text-primary, #abb2bf); }
      .logs-analysis-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 4px; }

      .logs-severity-badge { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 4px; text-transform: uppercase; }
      .logs-sev-error { background: rgba(224,108,117,0.2); color: #e06c75; }
      .logs-sev-warning { background: rgba(229,192,123,0.2); color: #e5c07b; }
      .logs-sev-info, .logs-sev-ok { background: rgba(98,198,120,0.2); color: #98c379; }

      /* Analyze trigger */
      .logs-analyze-trigger { display: flex; gap: 8px; flex-wrap: wrap; }

      /* Stats bar */
      .logs-stats { display: flex; gap: 16px; font-size: 13px; color: var(--text-secondary, #7a8394); }
      .logs-stat.error { color: #e06c75; }
      .logs-stat.warning { color: #e5c07b; }
      .logs-stat.info { color: var(--text-secondary, #7a8394); }

      /* Log entries */
      .logs-entries {
        flex: 1; overflow-y: auto; font-family: 'Fira Code', 'Consolas', monospace;
        font-size: 12px; background: var(--bg-secondary, #21252b);
        border: 1px solid var(--border-color, #3e4451); border-radius: 8px;
        padding: 8px; min-height: 0;
      }
      .logs-loading, .logs-empty { padding: 32px; text-align: center; color: var(--text-muted, #5c6370); font-size: 13px; }

      .logs-entry { display: grid; grid-template-columns: 100px 70px 200px 1fr; gap: 8px; padding: 2px 4px; border-radius: 4px; align-items: baseline; }
      .logs-entry:hover { background: var(--bg-hover, #2c313a); }
      .logs-entry-time { color: var(--text-muted, #5c6370); flex-shrink: 0; }
      .logs-entry-level { font-weight: 700; flex-shrink: 0; }
      .logs-entry-name { color: var(--text-muted, #5c6370); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .logs-entry-msg { color: var(--text-primary, #abb2bf); word-break: break-word; }
      .logs-entry-exc { grid-column: 1 / -1; margin: 2px 0 4px 8px; padding: 6px 10px; background: rgba(224,108,117,0.08); border-left: 2px solid #e06c75; border-radius: 4px; white-space: pre-wrap; font-size: 11px; color: #e06c75; overflow: hidden; }

      .logs-entry-error .logs-entry-level { color: #e06c75; }
      .logs-entry-critical .logs-entry-level { color: #e06c75; font-size: 13px; }
      .logs-entry-warning .logs-entry-level { color: #e5c07b; }
      .logs-entry-info .logs-entry-level { color: #61afef; }
      .logs-entry-debug .logs-entry-level { color: #5c6370; }
      .logs-entry-raw .logs-entry-level { color: #7a8394; }

      /* Modals */
      .logs-modal {
        position: fixed; inset: 0; background: rgba(0,0,0,0.6); z-index: 1000;
        display: flex; align-items: center; justify-content: center; padding: 16px;
      }
      .logs-modal.hidden { display: none; }
      .logs-modal-inner {
        background: var(--bg-primary, #282c34); border: 1px solid var(--border-color, #3e4451);
        border-radius: 10px; width: 100%; max-width: 720px; max-height: 80vh;
        display: flex; flex-direction: column; overflow: hidden;
      }
      .logs-modal-header { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px; font-weight: 600; font-size: 14px; border-bottom: 1px solid var(--border-color, #3e4451); }
      .logs-fix-content { flex: 1; overflow-y: auto; padding: 16px; font-size: 13px; line-height: 1.6; }
      .logs-fix-content pre { background: var(--bg-secondary, #21252b); padding: 10px; border-radius: 6px; overflow-x: auto; font-size: 12px; }
      .logs-modal-footer { padding: 10px 16px; display: flex; justify-content: flex-end; border-top: 1px solid var(--border-color, #3e4451); }
    `;
    document.head.appendChild(style);
  }

  return { render, init, injectStyles };
})();

window.NexusLogs = NexusLogs;
