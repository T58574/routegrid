window.NexusReminders = (function() {
    var _notifPermission = 'default';
    var _pollInterval = null;
    var _notifiedIds = new Set();

    // ── Init: request push permission + start polling ──────────
    function init() {
        if ('Notification' in window) {
            Notification.requestPermission().then(function(perm) {
                _notifPermission = perm;
            });
        }
        _startPolling();
    }

    function _startPolling() {
        if (_pollInterval) clearInterval(_pollInterval);
        _pollInterval = setInterval(_checkReminders, 60000);
    }

    function _checkReminders() {
        NexusAPI.get('/api/reminders').then(function(data) {
            var now = new Date();
            var fiveMin = 5 * 60 * 1000;
            (data.reminders || []).forEach(function(r) {
                if (r.is_done) return;
                var remindAt = new Date(r.remind_at);
                var diff = remindAt - now;

                // 5-minute warning
                var key5 = 'pre5_' + r.id;
                if (diff > 0 && diff <= fiveMin && !_notifiedIds.has(key5)) {
                    _notifiedIds.add(key5);
                    _sendPushNotif('⏰ Через 5 минут: ' + r.text);
                }

                // At-time (within 0..60s past)
                var keyNow = 'now_' + r.id;
                if (diff <= 0 && diff > -60000 && !_notifiedIds.has(keyNow)) {
                    _notifiedIds.add(keyNow);
                    _sendPushNotif('🔔 Напоминание: ' + r.text);
                    _showReminderToast(r.text);
                }
            });
        }).catch(console.error);
    }

    function _sendPushNotif(text) {
        if (_notifPermission === 'granted') {
            new Notification('NEXUS', { body: text });
        }
    }

    // ── Animated reminder toast (bottom-right) ─────────────────
    function _showReminderToast(text) {
        var container = document.getElementById('reminder-toast-container');
        if (!container) {
            container = document.createElement('div');
            container.id = 'reminder-toast-container';
            document.body.appendChild(container);
        }
        var toast = document.createElement('div');
        toast.className = 'reminder-toast';
        toast.innerHTML =
            '<div class="reminder-toast-icon">⏰</div>' +
            '<div class="reminder-toast-body">' +
                '<div class="reminder-toast-title">Напоминание</div>' +
                '<div class="reminder-toast-text">' + _esc(text) + '</div>' +
            '</div>' +
            '<button class="reminder-toast-close" title="Закрыть">&times;</button>';
        toast.querySelector('.reminder-toast-close').addEventListener('click', function() {
            _dismissToast(toast);
        });
        container.appendChild(toast);
        requestAnimationFrame(function() {
            requestAnimationFrame(function() { toast.classList.add('visible'); });
        });
        setTimeout(function() { _dismissToast(toast); }, 12000);
    }

    function _dismissToast(toast) {
        toast.classList.remove('visible');
        setTimeout(function() { if (toast.parentNode) toast.parentNode.removeChild(toast); }, 350);
    }

    // ── Helpers ────────────────────────────────────────────────
    function _esc(str) {
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function _fmtDateTime(isoStr) {
        if (!isoStr) return '—';
        try {
            return new Date(isoStr).toLocaleString('ru-RU', {
                day: '2-digit', month: '2-digit', year: 'numeric',
                hour: '2-digit', minute: '2-digit'
            });
        } catch(e) { return isoStr; }
    }

    function _gcalUrl(text, remindAt) {
        function fmt(d) {
            return d.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
        }
        var start = new Date(remindAt);
        var end = new Date(start.getTime() + 60 * 60 * 1000);
        return 'https://calendar.google.com/calendar/render?action=TEMPLATE' +
            '&text=' + encodeURIComponent(text) +
            '&dates=' + fmt(start) + '/' + fmt(end) +
            '&details=' + encodeURIComponent(text);
    }

    function _defaultDt() {
        var d = new Date(Date.now() + 60 * 60 * 1000);
        return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    }

    // ── Render ─────────────────────────────────────────────────
    function render(container) {
        container.innerHTML =
            '<h2 class="section-title">⏰ Напоминания</h2>' +
            '<div class="rem-layout">' +
                '<div class="card rem-form-card" id="rem-form-card"></div>' +
                '<div class="card rem-list-card" id="rem-list-card"></div>' +
            '</div>';
        _renderForm(container.querySelector('#rem-form-card'));
        _loadList(container.querySelector('#rem-list-card'));
    }

    // ── Create form ────────────────────────────────────────────
    function _renderForm(card) {
        card.innerHTML =
            '<div class="card-header"><h3>Новое напоминание</h3></div>' +
            '<div class="card-body">' +
                '<form id="rem-create-form" class="rem-form">' +
                    '<textarea id="rem-text" class="crud-input rem-textarea" placeholder="Текст напоминания..." rows="3" required></textarea>' +
                    '<input type="datetime-local" id="rem-dt" class="crud-input rem-dt-input" required>' +
                    '<button type="submit" id="rem-submit" class="crud-btn-submit rem-submit-btn">💾 Сохранить</button>' +
                '</form>' +
            '</div>';

        card.querySelector('#rem-dt').value = _defaultDt();

        card.querySelector('#rem-create-form').addEventListener('submit', async function(e) {
            e.preventDefault();
            var text = card.querySelector('#rem-text').value.trim();
            var dtVal = card.querySelector('#rem-dt').value;
            if (!text || !dtVal) return;
            var remindAt = new Date(dtVal).toISOString().slice(0, 19);
            var btn = card.querySelector('#rem-submit');
            btn.disabled = true;
            btn.textContent = 'Сохраняю...';
            try {
                await NexusAPI.post('/api/reminders', { text: text, remind_at: remindAt });
                card.querySelector('#rem-text').value = '';
                card.querySelector('#rem-dt').value = _defaultDt();
                var listCard = document.getElementById('rem-list-card');
                if (listCard) _loadList(listCard);
            } catch(err) {
                alert('Ошибка: ' + (err.message || 'не удалось создать напоминание'));
            } finally {
                btn.disabled = false;
                btn.textContent = '💾 Сохранить';
            }
        });
    }

    // ── List ───────────────────────────────────────────────────
    async function _loadList(card) {
        card.innerHTML =
            '<div class="card-header"><h3>Список напоминаний</h3></div>' +
            '<div class="card-body" id="rem-list-body">' +
                '<div class="loading"><span class="loading-spinner"></span></div>' +
            '</div>';
        var body = card.querySelector('#rem-list-body');
        try {
            var data = await NexusAPI.get('/api/reminders');
            var all = data.reminders || [];
            if (all.length === 0) {
                body.innerHTML = '<div class="text-muted" style="padding:12px 0">Напоминаний пока нет</div>';
                return;
            }
            var active = all.filter(function(r) { return !r.is_done; });
            var done = all.filter(function(r) { return r.is_done; });
            body.innerHTML = '';
            if (active.length > 0) {
                var lbl = document.createElement('div');
                lbl.className = 'rem-group-label';
                lbl.textContent = 'Активные';
                body.appendChild(lbl);
                active.forEach(function(r) { body.appendChild(_renderItem(r, card)); });
            }
            if (done.length > 0) {
                var lbl2 = document.createElement('div');
                lbl2.className = 'rem-group-label rem-group-done';
                lbl2.textContent = 'Выполненные';
                body.appendChild(lbl2);
                done.forEach(function(r) { body.appendChild(_renderItem(r, card)); });
            }
        } catch(err) {
            body.innerHTML = '<div class="error-msg">Ошибка загрузки</div>';
        }
    }

    function _renderItem(r, listCard) {
        var item = document.createElement('div');
        item.className = 'rem-item' + (r.is_done ? ' rem-item-done' : '');

        // Left: info
        var info = document.createElement('div');
        info.className = 'rem-item-info';

        var text = document.createElement('div');
        text.className = 'rem-item-text';
        text.textContent = r.text;

        var meta = document.createElement('div');
        meta.className = 'rem-item-meta';

        var timeSpan = document.createElement('span');
        timeSpan.className = 'rem-item-time';
        timeSpan.textContent = '📅 ' + _fmtDateTime(r.remind_at);
        meta.appendChild(timeSpan);

        if (r.repeat_cron) {
            var cronBadge = document.createElement('span');
            cronBadge.className = 'badge';
            cronBadge.textContent = '↺ ' + r.repeat_cron;
            meta.appendChild(cronBadge);
        }

        var statusBadge = document.createElement('span');
        statusBadge.className = 'rem-status ' + (r.is_done ? 'rem-status-done' : 'rem-status-active');
        statusBadge.textContent = r.is_done ? 'выполнено' : 'активно';
        meta.appendChild(statusBadge);

        info.appendChild(text);
        info.appendChild(meta);

        // Right: actions
        var actions = document.createElement('div');
        actions.className = 'rem-item-actions';

        if (!r.is_done) {
            var gcalBtn = document.createElement('a');
            gcalBtn.href = _gcalUrl(r.text, r.remind_at);
            gcalBtn.target = '_blank';
            gcalBtn.rel = 'noopener';
            gcalBtn.className = 'rem-gcal-btn';
            gcalBtn.title = 'Добавить в Google Calendar';
            gcalBtn.textContent = '📅';
            actions.appendChild(gcalBtn);
        }

        var delBtn = document.createElement('button');
        delBtn.className = 'crud-del-btn';
        delBtn.title = 'Удалить';
        delBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4h6v2"/></svg>';
        delBtn.addEventListener('click', async function() {
            if (!confirm('Удалить напоминание?')) return;
            try {
                await NexusAPI.httpDelete('/api/reminders/' + r.id);
                _loadList(listCard);
            } catch(err) {
                alert('Ошибка удаления');
            }
        });
        actions.appendChild(delBtn);

        item.appendChild(info);
        item.appendChild(actions);
        return item;
    }

    document.addEventListener('DOMContentLoaded', init);

    return { render: render };
})();
