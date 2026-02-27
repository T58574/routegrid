window.NexusSessions = (function() {
    var _container = null;
    var _searchTimeout = null;

    async function render(container) {
        _container = container;
        container.innerHTML =
            '<div class="sessions-tab">' +
                '<div class="sessions-tab-header">' +
                    '<h2 class="sessions-tab-title">Сессии</h2>' +
                    '<div class="sessions-tab-subtitle" id="sessions-count-label">Загрузка...</div>' +
                    '<input type="text" class="sessions-search" placeholder="Поиск по названию и содержимому..." />' +
                '</div>' +
                '<div class="sessions-tab-list"></div>' +
            '</div>';

        container.querySelector('.sessions-search').addEventListener('input', function(e) {
            var q = e.target.value;
            clearTimeout(_searchTimeout);
            _searchTimeout = setTimeout(function() { _loadSessions(q); }, 400);
        });

        _loadSessions();
    }

    async function _loadSessions(query) {
        var url = '/api/sessions' + (query ? '?q=' + encodeURIComponent(query) : '');
        try {
            var data = await NexusAPI.get(url);
            var sessions = data.sessions || [];
            _renderList(sessions);
            var label = _container && _container.querySelector('#sessions-count-label');
            if (label) {
                var n = sessions.length;
                label.textContent = n === 0 ? 'Нет сессий' : n + ' ' + _pluralSessions(n);
            }
        } catch (e) {
            var list = _container && _container.querySelector('.sessions-tab-list');
            if (list) list.innerHTML = '<div class="sessions-empty"><div class="sessions-empty-icon">💬</div><p>Ошибка загрузки сессий</p></div>';
        }
    }

    function _pluralSessions(n) {
        if (n % 10 === 1 && n % 100 !== 11) return 'сессия';
        if (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20)) return 'сессии';
        return 'сессий';
    }

    function _renderList(sessions) {
        var list = _container && _container.querySelector('.sessions-tab-list');
        if (!list) return;

        if (sessions.length === 0) {
            list.innerHTML =
                '<div class="sessions-empty">' +
                    '<div class="sessions-empty-icon">💬</div>' +
                    '<p>Нет сессий. Начните первый чат \u2192</p>' +
                '</div>';
            return;
        }

        var currentId = String(window._currentSessionId || '');
        list.innerHTML = sessions.map(function(s, i) {
            var name = (s.name && s.name.trim()) ? s.name : 'Новый чат';
            var count = _formatCount(s.message_count || 0);
            var date = _formatRelativeDate(s.last_active || s.created_at);
            var isActive = currentId && String(s.id) === currentId;
            var previewHtml = '';
            if (s.first_message) {
                var text = s.first_message.length > 120
                    ? s.first_message.slice(0, 120) + '...'
                    : s.first_message;
                previewHtml = '<div class="session-card-preview">' + _esc(text) + '</div>';
            }
            var delay = Math.min(i * 40, 400);
            return (
                '<div class="session-card' + (isActive ? ' session-card-active' : '') + '"' +
                    ' data-id="' + _esc(String(s.id)) + '"' +
                    ' style="animation-delay:' + delay + 'ms">' +
                    '<div class="session-card-body">' +
                        '<div class="session-card-name">' + _esc(name) + '</div>' +
                        '<div class="session-card-meta">' +
                            '<span class="session-card-date">' + _esc(date) + '</span>' +
                            '<span class="session-card-count">' + _esc(count) + '</span>' +
                        '</div>' +
                        previewHtml +
                    '</div>' +
                    '<button class="session-card-delete" title="Удалить">\u00d7</button>' +
                '</div>'
            );
        }).join('');

        list.querySelectorAll('.session-card').forEach(function(card) {
            var id = card.dataset.id;
            card.querySelector('.session-card-body').addEventListener('click', function() {
                _openSession(id);
            });
            card.querySelector('.session-card-delete').addEventListener('click', function(e) {
                e.stopPropagation();
                _deleteSession(id);
            });
        });
    }

    function _formatRelativeDate(dateStr) {
        if (!dateStr) return '';
        var date = new Date(dateStr);
        var diff = Math.floor((Date.now() - date.getTime()) / 1000);
        if (diff < 60) return 'только что';
        if (diff < 3600) return Math.floor(diff / 60) + ' мин назад';
        if (diff < 86400) return Math.floor(diff / 3600) + ' ч назад';
        if (diff < 7 * 86400) return Math.floor(diff / 86400) + ' дн назад';
        if (diff < 14 * 86400) return '1 нед назад';
        if (diff < 21 * 86400) return '2 нед назад';
        var d = String(date.getDate()).padStart(2, '0');
        var m = String(date.getMonth() + 1).padStart(2, '0');
        var y = date.getFullYear();
        return d + '.' + m + '.' + y;
    }

    function _formatCount(n) {
        if (n === 1) return '1 сообщение';
        if (n >= 2 && n <= 4) return n + ' сообщения';
        return n + ' сообщений';
    }

    async function _deleteSession(id) {
        try {
            await NexusAPI.httpDelete('/api/sessions/' + id);
        } catch (e) {
            console.error('Failed to delete session:', e);
        }
        var search = _container && _container.querySelector('.sessions-search');
        var q = search ? search.value.trim() : '';
        _loadSessions(q);
    }

    function _openSession(id) {
        window._pendingSessionId = id;
        NexusApp.navigate('chat');
    }

    function _esc(str) {
        return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    return { render: render, openSession: _openSession };
})();
