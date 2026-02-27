window.NexusBudget = (function() {
    var _modal = null;
    var _period = 'today';
    var _stats = null;
    var _limits = [];
    var _blockedProviders = new Set();
    var _refreshTimer = null;

    var KNOWN_PROVIDERS = ['groq', 'gemini', 'cerebras', 'openrouter', 'moonshot', 'sambanova', 'cloudflare', 'mistral', 'zai'];

    function init() {
        _createModal();
        _createIndicator();
        _refresh();
        _refreshTimer = setInterval(_refresh, 60000);
    }

    function _createIndicator() {
        var headerRight = document.querySelector('.header-right');
        if (!headerRight) return;
        var btn = document.createElement('button');
        btn.id = 'budget-indicator';
        btn.className = 'budget-indicator-btn';
        btn.title = 'Бюджет токенов';
        btn.textContent = '$0.00 / день';
        btn.addEventListener('click', open);
        // Insert before first child (before connection dot)
        var dot = document.getElementById('connection-dot');
        headerRight.insertBefore(btn, dot || headerRight.firstChild);
    }

    function _createModal() {
        _modal = document.createElement('div');
        _modal.id = 'budget-modal';
        _modal.className = 'modal-overlay hidden';
        _modal.innerHTML =
            '<div class="modal-card budget-modal-card">' +
                '<div class="modal-header">' +
                    '<span class="modal-label">БЮДЖЕТ ТОКЕНОВ</span>' +
                    '<button class="modal-close" id="budget-modal-close">&times;</button>' +
                '</div>' +
                '<div class="budget-period-switcher">' +
                    '<button class="budget-period-btn active" data-period="today">Сегодня</button>' +
                    '<button class="budget-period-btn" data-period="week">Неделя</button>' +
                    '<button class="budget-period-btn" data-period="month">Месяц</button>' +
                '</div>' +
                '<div id="budget-summary" class="budget-summary"></div>' +
                '<div id="budget-providers" class="budget-providers"></div>' +
                '<div id="budget-top-models" class="budget-top-models"></div>' +
                '<div class="budget-limits-form">' +
                    '<div class="budget-limits-title">Лимиты по провайдерам (USD)</div>' +
                    '<div id="budget-limits-list" class="budget-limits-list"></div>' +
                    '<button id="budget-save-limits" class="budget-save-btn">Сохранить</button>' +
                '</div>' +
            '</div>';
        document.body.appendChild(_modal);

        document.getElementById('budget-modal-close').addEventListener('click', close);
        _modal.addEventListener('click', function(e) { if (e.target === _modal) close(); });

        _modal.querySelectorAll('.budget-period-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                _modal.querySelectorAll('.budget-period-btn').forEach(function(b) { b.classList.remove('active'); });
                this.classList.add('active');
                _period = this.dataset.period;
                _render();
            });
        });

        document.getElementById('budget-save-limits').addEventListener('click', _saveLimits);
    }

    function open() {
        _refresh();
        if (_modal) _modal.classList.remove('hidden');
    }

    function close() {
        if (_modal) _modal.classList.add('hidden');
    }

    function _refresh() {
        Promise.all([
            NexusAPI.get('/api/budget/stats'),
            NexusAPI.get('/api/budget/limits')
        ]).then(function(results) {
            _stats = results[0];
            _limits = results[1] || [];
            _updateBlockedProviders();
            _updateIndicator();
            _render();
        }).catch(function(e) { console.error('Budget refresh:', e); });
    }

    function _updateBlockedProviders() {
        _blockedProviders.clear();
        if (!_stats) return;
        var byProvider = (_stats.today || {}).by_provider || {};
        _limits.forEach(function(limit) {
            if (limit.day_limit_usd > 0) {
                var cost = (byProvider[limit.provider] || {}).cost_usd || 0;
                if (cost >= limit.day_limit_usd) _blockedProviders.add(limit.provider);
            }
        });
    }

    function _updateIndicator() {
        var el = document.getElementById('budget-indicator');
        if (!el || !_stats) return;
        var cost = (_stats.today || {}).cost_usd || 0;
        el.textContent = '$' + cost.toFixed(2) + ' / день';
    }

    function _render() {
        if (!_stats || !_modal) return;
        var periodData = _stats[_period] || {};
        var byProvider = periodData.by_provider || {};

        // Summary
        var summaryEl = document.getElementById('budget-summary');
        if (summaryEl) {
            var tokens = periodData.tokens || 0;
            var cost = periodData.cost_usd || 0;
            summaryEl.innerHTML =
                '<div class="budget-sum-tokens">' + _fmtTokens(tokens) + ' токенов</div>' +
                '<div class="budget-sum-cost">$' + cost.toFixed(4) + '</div>';
        }

        // Provider bars
        var providersEl = document.getElementById('budget-providers');
        if (providersEl) {
            var providers = Object.keys(byProvider);
            if (providers.length === 0) {
                providersEl.innerHTML = '<div class="budget-empty">Нет данных за этот период</div>';
            } else {
                var maxTokens = Math.max.apply(null, providers.map(function(p) { return byProvider[p].tokens || 0; }));
                providersEl.innerHTML = providers.map(function(pname) {
                    var pdata = byProvider[pname];
                    var ptokens = pdata.tokens || 0;
                    var pcost = pdata.cost_usd || 0;
                    var barPct = maxTokens > 0 ? (ptokens / maxTokens * 100) : 0;

                    var limit = _limits.find(function(l) { return l.provider === pname; });
                    var dayLimit = limit ? limit.day_limit_usd : 0;
                    var limitLine = '';
                    if (_period === 'today' && dayLimit > 0) {
                        var limitPct = Math.min((pcost / dayLimit) * 100, 100);
                        var barClass = limitPct >= 100 ? 'bar-full' : limitPct >= 80 ? 'bar-warn' : 'bar-ok';
                        limitLine =
                            '<div class="budget-bar-track"><div class="budget-bar-fill ' + barClass + '" style="width:' + limitPct.toFixed(1) + '%"></div></div>' +
                            '<span class="budget-limit-label">$' + pcost.toFixed(4) + ' / $' + dayLimit.toFixed(2) + '</span>';
                    } else {
                        limitLine = '<div class="budget-bar-track"><div class="budget-bar-fill bar-ok" style="width:' + barPct.toFixed(1) + '%"></div></div>';
                    }

                    var badge = _blockedProviders.has(pname) ? '<span class="budget-blocked-badge">ЛИМИТ</span>' : '';
                    return '<div class="budget-provider-row">' +
                        '<div class="budget-provider-header">' +
                            '<span class="budget-provider-name">' + pname + '</span>' +
                            badge +
                            '<span class="budget-provider-tokens">' + _fmtTokens(ptokens) + '</span>' +
                        '</div>' +
                        limitLine +
                    '</div>';
                }).join('');
            }
        }

        // Top models table
        var topEl = document.getElementById('budget-top-models');
        if (topEl) {
            var top = _stats.top_models || [];
            if (top.length > 0) {
                topEl.innerHTML =
                    '<div class="budget-section-title">Топ моделей</div>' +
                    '<table class="budget-table">' +
                        '<thead><tr><th>Модель</th><th>Провайдер</th><th>Токены</th><th>Стоимость</th></tr></thead>' +
                        '<tbody>' + top.map(function(m) {
                            return '<tr>' +
                                '<td class="budget-model-name">' + _esc(m.model) + '</td>' +
                                '<td>' + _esc(m.provider || '—') + '</td>' +
                                '<td>' + _fmtTokens(m.tokens || 0) + '</td>' +
                                '<td>$' + (m.cost_usd || 0).toFixed(4) + '</td>' +
                            '</tr>';
                        }).join('') + '</tbody>' +
                    '</table>';
            } else {
                topEl.innerHTML = '';
            }
        }

        _renderLimitsForm();
    }

    function _renderLimitsForm() {
        var listEl = document.getElementById('budget-limits-list');
        if (!listEl) return;

        var providers = new Set(KNOWN_PROVIDERS);
        if (_stats) {
            Object.keys((_stats.today || {}).by_provider || {}).forEach(function(p) { providers.add(p); });
        }
        _limits.forEach(function(l) { providers.add(l.provider); });

        listEl.innerHTML = Array.from(providers).sort().map(function(pname) {
            var existing = _limits.find(function(l) { return l.provider === pname; }) || {};
            var dayVal = (existing.day_limit_usd || 0).toFixed(2);
            var monthVal = (existing.month_limit_usd || 0).toFixed(2);
            return '<div class="budget-limit-row">' +
                '<span class="budget-limit-name">' + pname + '</span>' +
                '<label>День: <input type="number" min="0" step="0.01" class="budget-limit-input" data-provider="' + pname + '" data-type="day" value="' + dayVal + '"></label>' +
                '<label>Месяц: <input type="number" min="0" step="0.01" class="budget-limit-input" data-provider="' + pname + '" data-type="month" value="' + monthVal + '"></label>' +
            '</div>';
        }).join('');
    }

    function _saveLimits() {
        var rows = {};
        _modal.querySelectorAll('.budget-limit-input').forEach(function(inp) {
            var p = inp.dataset.provider;
            var t = inp.dataset.type;
            if (!rows[p]) rows[p] = { day: 0, month: 0 };
            rows[p][t] = parseFloat(inp.value) || 0;
        });

        var promises = Object.keys(rows).map(function(pname) {
            return NexusAPI.post('/api/budget/limits', {
                provider: pname,
                day_limit_usd: rows[pname].day,
                month_limit_usd: rows[pname].month
            });
        });

        Promise.all(promises).then(function() {
            _refresh();
            var btn = document.getElementById('budget-save-limits');
            if (btn) { btn.textContent = 'Сохранено!'; setTimeout(function() { btn.textContent = 'Сохранить'; }, 2000); }
        }).catch(console.error);
    }

    function onBudgetAlert(data) {
        var pct = Math.round((data.pct || 0) * 100);
        var todayCost = (data.today_cost || 0).toFixed(2);
        var dayLimit = (data.day_limit || 0).toFixed(2);
        var icon = pct >= 100 ? '\uD83D\uDEAB' : '\u26A0\uFE0F';
        var msg = icon + ' ' + data.provider + ': использовано ' + pct + '% дневного лимита ($' + todayCost + ' из $' + dayLimit + ')';
        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast(msg);
        _refresh();
    }

    function _fmtTokens(n) {
        if (n >= 1000000) return (n / 1000000).toFixed(1) + 'M';
        if (n >= 1000) return Math.round(n / 1000) + 'K';
        return String(Math.round(n));
    }

    function _esc(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    function isProviderBlocked(provider) {
        return _blockedProviders.has(provider);
    }

    return { init: init, open: open, close: close, onBudgetAlert: onBudgetAlert, isProviderBlocked: isProviderBlocked };
})();
