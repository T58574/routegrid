window.NexusTimeline = (function() {
    var _overlay = null;
    var _isOpen = false;
    var _currentPeriod = 'day';

    var ICONS = {
        session_start: '▶',
        session_end: '⏹',
        tool_call: '🔧',
        reminder_fired: '🔔',
        macro_executed: '⚡',
        model_switched: '🔄'
    };

    function open() {
        if (_isOpen) return;
        if (!_overlay) _build();
        document.body.appendChild(_overlay);
        requestAnimationFrame(function() {
            _overlay.classList.add('open');
        });
        _isOpen = true;
        _loadDay();
    }

    function close() {
        if (!_isOpen || !_overlay) return;
        _overlay.classList.remove('open');
        _isOpen = false;
        setTimeout(function() {
            if (_overlay && _overlay.parentNode) _overlay.parentNode.removeChild(_overlay);
        }, 320);
    }

    function toggle() {
        if (_isOpen) close(); else open();
    }

    function _build() {
        _overlay = document.createElement('div');
        _overlay.className = 'timeline-overlay';
        _overlay.innerHTML =
            '<div class="timeline-panel">' +
                '<div class="timeline-header">' +
                    '<h3>Timeline</h3>' +
                    '<button class="timeline-close">&times;</button>' +
                '</div>' +
                '<div class="timeline-stats"></div>' +
                '<div class="timeline-tabs">' +
                    '<button class="timeline-tab active" data-period="day">Сегодня</button>' +
                    '<button class="timeline-tab" data-period="week">Неделя</button>' +
                    '<button class="timeline-tab" data-period="month">Месяц</button>' +
                '</div>' +
                '<div class="timeline-content"></div>' +
            '</div>';

        _overlay.addEventListener('click', function(e) {
            if (e.target === _overlay) close();
        });

        _overlay.querySelector('.timeline-close').addEventListener('click', close);

        _overlay.querySelectorAll('.timeline-tab').forEach(function(tab) {
            tab.addEventListener('click', function() {
                _overlay.querySelectorAll('.timeline-tab').forEach(function(t) {
                    t.classList.remove('active');
                });
                tab.classList.add('active');
                _currentPeriod = tab.dataset.period;
                if (_currentPeriod === 'day') {
                    _loadDay();
                } else {
                    _loadStats(_currentPeriod);
                }
            });
        });
    }

    function _today() {
        var d = new Date();
        var y = d.getFullYear();
        var m = String(d.getMonth() + 1).padStart(2, '0');
        var day = String(d.getDate()).padStart(2, '0');
        return y + '-' + m + '-' + day;
    }

    async function _loadDay() {
        var content = _overlay.querySelector('.timeline-content');
        content.innerHTML = '<div class="timeline-empty">Загрузка...</div>';
        try {
            var data = await NexusAPI.get('/api/timeline?date=' + _today());
            _renderStats(data.stats || {});
            _renderDayFromHours(data.hours || {});
        } catch (e) {
            content.innerHTML = '<div class="timeline-empty">Ошибка загрузки</div>';
        }
    }

    async function _loadStats(period) {
        var content = _overlay.querySelector('.timeline-content');
        content.innerHTML = '<div class="timeline-empty">Загрузка...</div>';
        var statsEl = _overlay.querySelector('.timeline-stats');
        statsEl.innerHTML = '';
        try {
            var data = await NexusAPI.get('/api/timeline/stats?period=' + period);
            _renderAggStats(data);
        } catch (e) {
            content.innerHTML = '<div class="timeline-empty">Ошибка загрузки</div>';
        }
    }

    function _renderStats(stats) {
        var el = _overlay.querySelector('.timeline-stats');
        var sessions = stats.sessions || 0;
        var tools = stats.tool_calls || 0;
        var tokens = stats.total_tokens || 0;
        el.innerHTML =
            '<span>' +
                '<span class="timeline-stat-value">' + sessions + '</span> сессий' +
            '</span>' +
            '<span>' +
                '<span class="timeline-stat-value">' + tools + '</span> инструментов' +
            '</span>' +
            '<span>' +
                '<span class="timeline-stat-value">' + _fmtTokens(tokens) + '</span> токенов' +
            '</span>';
    }

    function _renderDayFromHours(hoursMap) {
        var content = _overlay.querySelector('.timeline-content');
        var hourKeys = Object.keys(hoursMap).sort();
        if (!hourKeys.length) {
            content.innerHTML = '<div class="timeline-empty">Событий за сегодня нет</div>';
            return;
        }

        var html = '';
        hourKeys.forEach(function(hour) {
            html += '<div class="timeline-hour">' +
                '<div class="timeline-hour-label">' + hour + ':00</div>';
            hoursMap[hour].forEach(function(ev) {
                var icon = ICONS[ev.type] || '•';
                var time = ev.created_at ? ev.created_at.slice(11, 16) : '';
                var title = DOMPurify.sanitize(ev.title || ev.type);
                var metaHtml = '';
                if (ev.type === 'tool_call' && ev.metadata) {
                    var meta = typeof ev.metadata === 'string' ? ev.metadata : JSON.stringify(ev.metadata, null, 2);
                    metaHtml = '<div class="timeline-event-meta">' + DOMPurify.sanitize(meta) + '</div>';
                }
                var tokensUsed = ev.tokens_used || 0;
                html += '<div class="timeline-event" data-type="' + _esc(ev.type) + '">' +
                    '<div class="timeline-event-icon">' + icon + '</div>' +
                    '<div class="timeline-event-body">' +
                        '<div class="timeline-event-title">' + title + '</div>' +
                        '<div class="timeline-event-time">' + _esc(time) + '</div>' +
                        metaHtml +
                    '</div>' +
                    (tokensUsed ? '<div class="timeline-event-tokens">' + _fmtTokens(tokensUsed) + '</div>' : '') +
                '</div>';
            });
            html += '</div>';
        });

        content.innerHTML = html;

        content.querySelectorAll('.timeline-event[data-type="tool_call"]').forEach(function(el) {
            el.addEventListener('click', function() {
                el.classList.toggle('expanded');
            });
        });
    }

    function _renderAggStats(data) {
        var content = _overlay.querySelector('.timeline-content');
        var days = data.daily_activity || [];
        var topTools = data.top_tools || [];

        var statsEl = _overlay.querySelector('.timeline-stats');
        statsEl.innerHTML =
            '<span>' +
                '<span class="timeline-stat-value">' + (data.sessions_count || 0) + '</span> сессий' +
            '</span>' +
            '<span>' +
                '<span class="timeline-stat-value">' + (data.tool_calls_count || 0) + '</span> инструментов' +
            '</span>' +
            '<span>' +
                '<span class="timeline-stat-value">' + _fmtTokens(data.total_tokens || 0) + '</span> токенов' +
            '</span>';

        var html = '<div class="timeline-agg-stats">' +
            '<div class="timeline-agg-stat"><div class="value">' + (data.sessions_count || 0) + '</div><div class="label">Сессий</div></div>' +
            '<div class="timeline-agg-stat"><div class="value">' + (data.tool_calls_count || 0) + '</div><div class="label">Инструментов</div></div>' +
            '<div class="timeline-agg-stat"><div class="value">' + _fmtTokens(data.total_tokens || 0) + '</div><div class="label">Токенов</div></div>' +
            '<div class="timeline-agg-stat"><div class="value">' + (data.total_events || 0) + '</div><div class="label">Событий</div></div>' +
        '</div>';

        if (days.length) {
            var maxVal = 0;
            days.forEach(function(d) { if ((d.events || 0) > maxVal) maxVal = d.events; });
            html += '<div class="timeline-bars">';
            days.forEach(function(d) {
                var pct = maxVal > 0 ? Math.round((d.events / maxVal) * 100) : 0;
                var label = d.date ? d.date.slice(5) : '';
                html += '<div class="timeline-bar-item">' +
                    '<div class="timeline-bar" style="height:' + pct + '%"></div>' +
                    '<span class="timeline-bar-label">' + _esc(label) + '</span>' +
                '</div>';
            });
            html += '</div>';
        }

        if (topTools.length) {
            var maxCount = topTools[0].count || 1;
            html += '<div class="timeline-top-tools">';
            topTools.forEach(function(t) {
                var pct = Math.round((t.count / maxCount) * 100);
                html += '<div class="timeline-tool-row">' +
                    '<span>' + _esc(t.name || '') + '</span>' +
                    '<div class="timeline-tool-bar"><div class="timeline-tool-bar-fill" style="width:' + pct + '%"></div></div>' +
                    '<span class="timeline-tool-count">' + (t.count || 0) + '</span>' +
                '</div>';
            });
            html += '</div>';
        }

        if (!days.length && !topTools.length) {
            html += '<div class="timeline-empty">Нет данных за период</div>';
        }

        content.innerHTML = html;
    }

    function _fmtTokens(n) {
        if (n >= 1000) return (n / 1000).toFixed(1) + 'k';
        return String(n);
    }

    function _esc(str) {
        return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    return { open: open, close: close, toggle: toggle };
})();
