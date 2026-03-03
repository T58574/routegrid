window.NexusSessions = (function() {
    var _container = null;
    var _searchTimeout = null;
    var _selectedSessionId = '';
    var _latestSessions = [];

    async function render(container) {
        _container = container;
        _selectedSessionId = String(window._currentSessionId || '');
        container.innerHTML =
            '<div class="sessions-tab">' +
                '<div class="sessions-tab-header">' +
                    '<h2 class="sessions-tab-title">Сессии</h2>' +
                    '<div class="sessions-tab-subtitle" id="sessions-count-label">Загрузка...</div>' +
                    '<input type="text" class="sessions-search" placeholder="Поиск по названию и содержимому..." />' +
                '</div>' +
                '<div class="sessions-achievements-showcase" id="sessions-achievements-showcase">' +
                    '<div class="sessions-achievements-loading">Загрузка витрины достижений...</div>' +
                '</div>' +
                '<div class="sessions-tab-list"></div>' +
            '</div>';

        container.querySelector('.sessions-search').addEventListener('input', function(e) {
            var q = e.target.value;
            clearTimeout(_searchTimeout);
            _searchTimeout = setTimeout(function() { _loadSessions(q); }, 400);
        });

        _loadShowcase();
        _loadSessions();
    }

    async function _loadSessions(query) {
        var url = '/api/sessions' + (query ? '?q=' + encodeURIComponent(query) : '');
        try {
            var data = await NexusAPI.get(url);
            var sessions = data.sessions || [];
            _latestSessions = sessions;
            _renderList(sessions);
            _syncSelectedSession(sessions);
            var label = _container && _container.querySelector('#sessions-count-label');
            if (label) {
                var n = sessions.length;
                label.textContent = n === 0 ? 'Нет сессий' : n + ' ' + _pluralSessions(n);
            }
        } catch (e) {
            var list = _container && _container.querySelector('.sessions-tab-list');
            if (list) {
                list.innerHTML = '<div class="sessions-empty"><div class="sessions-empty-icon">💬</div><p>Ошибка загрузки сессий</p></div>';
            }
        }
    }

    function _syncSelectedSession(sessions) {
        if (!sessions.length) {
            _selectedSessionId = '';
            _renderSessionAchievementsEmpty();
            return;
        }
        var ids = sessions.map(function(s) { return String(s.id); });
        if (!_selectedSessionId || ids.indexOf(_selectedSessionId) === -1) {
            _selectedSessionId = ids[0];
        }
        _loadSessionAchievements(_selectedSessionId);
    }

    async function _loadShowcase() {
        var root = _container && _container.querySelector('#sessions-achievements-showcase');
        if (!root) return;

        try {
            var results = await Promise.all([
                NexusAPI.get('/api/sessions/achievements/summary'),
                NexusAPI.get('/api/sessions/achievements/history?limit=20'),
            ]);
            _renderShowcase(root, results[0] || {}, (results[1] && results[1].history) || []);
        } catch (e) {
            root.innerHTML =
                '<div class="sessions-achievements-error">' +
                    '<strong>Витрина достижений недоступна</strong>' +
                    '<p>Проверьте API и попробуйте обновить страницу.</p>' +
                '</div>';
        }
    }

    function _renderShowcase(root, summary, history) {
        var totals = (summary && summary.totals) || {};
        var sessionsTracked = Number(totals.sessions_tracked || 0);
        var uniqueUnlocked = Number(totals.unique_unlocked || 0);
        var achievementsTotal = Number(totals.achievements_total || 0);
        var unlockEventsTotal = Number(totals.unlock_events_total || 0);
        var uniqueProgressPct = Number(totals.unique_progress_pct || 0);

        root.innerHTML =
            '<div class="sessions-achievements-header">' +
                '<div>' +
                    '<div class="sessions-achievements-title">Витрина достижений</div>' +
                    '<div class="sessions-achievements-subtitle">Автоматический подсчет по сообщениям сессий</div>' +
                '</div>' +
                '<button class="sessions-achievements-recompute" type="button">Пересчитать</button>' +
            '</div>' +
            '<div class="sessions-achievements-stats">' +
                _statCard('Сессий учтено', sessionsTracked) +
                _statCard('Уникальных достижений', uniqueUnlocked + ' / ' + achievementsTotal) +
                _statCard('Событий разблокировки', unlockEventsTotal) +
                _statCard('Общий прогресс', uniqueProgressPct + '%') +
            '</div>' +
            '<div class="sessions-achievements-grid">' +
                '<div class="sessions-achievements-col">' +
                    '<div class="sessions-achievements-col-title">Достижения выбранной сессии</div>' +
                    '<div id="session-achievements-panel" class="session-achievements-panel">' +
                        '<div class="session-achievements-placeholder">Выберите сессию для просмотра достижений.</div>' +
                    '</div>' +
                '</div>' +
                '<div class="sessions-achievements-col">' +
                    '<div class="sessions-achievements-col-title">История разблокировок</div>' +
                    '<div class="session-achievements-history">' + _renderHistory(history) + '</div>' +
                '</div>' +
            '</div>';

        var recomputeBtn = root.querySelector('.sessions-achievements-recompute');
        if (recomputeBtn) {
            recomputeBtn.addEventListener('click', async function() {
                recomputeBtn.disabled = true;
                recomputeBtn.textContent = 'Пересчет...';
                try {
                    await NexusAPI.post('/api/sessions/achievements/recompute');
                    await _loadShowcase();
                    if (_selectedSessionId) {
                        await _loadSessionAchievements(_selectedSessionId);
                    }
                } catch (e) {
                    console.error('Failed to recompute achievements:', e);
                } finally {
                    recomputeBtn.disabled = false;
                    recomputeBtn.textContent = 'Пересчитать';
                }
            });
        }

        var historyButtons = root.querySelectorAll('.session-achievement-open');
        historyButtons.forEach(function(btn) {
            btn.addEventListener('click', function() {
                var sessionId = btn.getAttribute('data-session-id') || '';
                if (!sessionId) return;
                _selectedSessionId = sessionId;
                _renderList(_latestSessions || []);
                _loadSessionAchievements(sessionId);
                _openSession(sessionId);
            });
        });
    }

    function _statCard(label, value) {
        return (
            '<div class="sessions-achievements-stat">' +
                '<div class="sessions-achievements-stat-value">' + _esc(String(value)) + '</div>' +
                '<div class="sessions-achievements-stat-label">' + _esc(label) + '</div>' +
            '</div>'
        );
    }

    function _renderHistory(history) {
        if (!history || !history.length) {
            return '<div class="session-achievements-empty">Пока нет разблокированных достижений.</div>';
        }
        return history.map(function(item) {
            var at = _formatDate(item.unlocked_at);
            var title = item.achievement_name || item.achievement_id || 'achievement';
            var sid = String(item.session_id || '');
            var sname = item.session_name && item.session_name.trim()
                ? item.session_name.trim()
                : 'Без названия';
            return (
                '<div class="session-achievement-history-item">' +
                    '<div class="session-achievement-history-main">' +
                        '<div class="session-achievement-history-title">' + _esc(title) + '</div>' +
                        '<div class="session-achievement-history-meta">' + _esc(at) + '</div>' +
                        '<div class="session-achievement-history-session">' + _esc(sname) + '</div>' +
                    '</div>' +
                    '<button class="session-achievement-open" data-session-id="' + _esc(sid) + '" type="button">Открыть</button>' +
                '</div>'
            );
        }).join('');
    }

    async function _loadSessionAchievements(sessionId) {
        var panel = _container && _container.querySelector('#session-achievements-panel');
        if (!panel) return;
        if (!sessionId) {
            _renderSessionAchievementsEmpty();
            return;
        }

        panel.innerHTML = '<div class="session-achievements-loading">Загрузка достижений...</div>';
        try {
            var data = await NexusAPI.get("/api/sessions/" + encodeURIComponent(sessionId) + "/achievements");
            var summary = data.summary || {};
            var achievements = data.achievements || [];
            var session = data.session || {};
            var headName = (session.name && session.name.trim()) ? session.name : 'Без названия';

            panel.innerHTML =
                '<div class="session-achievements-head">' +
                    '<div>' +
                        '<div class="session-achievements-session-name">' + _esc(headName) + '</div>' +
                        '<div class="session-achievements-progress">' +
                            _esc(String(summary.unlocked_count || 0)) + ' / ' + _esc(String(summary.achievements_total || 0)) +
                        '</div>' +
                    '</div>' +
                    '<button class="session-achievement-open" data-session-id="' + _esc(sessionId) + '" type="button">Открыть чат</button>' +
                '</div>' +
                '<div class="session-achievements-list">' +
                    _renderAchievementCards(achievements) +
                '</div>';

            var openBtn = panel.querySelector('.session-achievement-open');
            if (openBtn) {
                openBtn.addEventListener('click', function() {
                    _openSession(sessionId);
                });
            }
        } catch (e) {
            panel.innerHTML = '<div class="session-achievements-error">Не удалось загрузить достижения выбранной сессии.</div>';
        }
    }

    function _renderSessionAchievementsEmpty() {
        var panel = _container && _container.querySelector('#session-achievements-panel');
        if (!panel) return;
        panel.innerHTML = '<div class="session-achievements-empty">Нет доступной сессии для витрины.</div>';
    }

    function _renderAchievementCards(achievements) {
        if (!achievements || !achievements.length) {
            return '<div class="session-achievements-empty">Достижения еще не рассчитаны.</div>';
        }
        return achievements.map(function(a) {
            var stateClass = a.unlocked ? ' unlocked' : ' locked';
            var current = Number(a.current || 0);
            var target = Number(a.target || 0);
            var pct = Number(a.progress_pct || 0);
            var meta = target > 0 ? (current + ' / ' + target) : String(current);
            return (
                '<div class="session-achievement-card' + stateClass + '">' +
                    '<div class="session-achievement-card-title">' + _esc(a.name || a.id || 'achievement') + '</div>' +
                    '<div class="session-achievement-card-desc">' + _esc(a.desc || '') + '</div>' +
                    '<div class="session-achievement-card-meta">' + _esc(meta) + '</div>' +
                    '<div class="session-achievement-bar"><div style="width:' + _esc(String(pct)) + '%"></div></div>' +
                '</div>'
            );
        }).join('');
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
                    '<p>Нет сессий. Начните первый чат →</p>' +
                '</div>';
            return;
        }

        var currentId = String(window._currentSessionId || '');
        var showcaseId = String(_selectedSessionId || '');
        list.innerHTML = sessions.map(function(s, i) {
            var name = (s.name && s.name.trim()) ? s.name : 'Новый чат';
            var count = _formatCount(s.message_count || 0);
            var date = _formatRelativeDate(s.last_active || s.created_at);
            var isActive = currentId && String(s.id) === currentId;
            var isShowcase = showcaseId && String(s.id) === showcaseId;
            var previewHtml = '';
            if (s.first_message) {
                var text = s.first_message.length > 120
                    ? s.first_message.slice(0, 120) + '...'
                    : s.first_message;
                previewHtml = '<div class="session-card-preview">' + _esc(text) + '</div>';
            }
            var delay = Math.min(i * 40, 400);
            return (
                '<div class="session-card' +
                    (isActive ? ' session-card-active' : '') +
                    (isShowcase ? ' session-card-showcase' : '') + '"' +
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
                    '<button class="session-card-showcase-btn" title="Показать достижения">Витрина</button>' +
                    '<button class="session-card-delete" title="Удалить">×</button>' +
                '</div>'
            );
        }).join('');

        list.querySelectorAll('.session-card').forEach(function(card) {
            var id = card.dataset.id;
            var body = card.querySelector('.session-card-body');
            var del = card.querySelector('.session-card-delete');
            var showBtn = card.querySelector('.session-card-showcase-btn');
            if (body) {
                body.addEventListener('click', function() { _openSession(id); });
            }
            if (del) {
                del.addEventListener('click', function(e) {
                    e.stopPropagation();
                    _deleteSession(id);
                });
            }
            if (showBtn) {
                showBtn.addEventListener('click', function(e) {
                    e.stopPropagation();
                    _selectedSessionId = String(id);
                    _renderList(_latestSessions || []);
                    _loadSessionAchievements(id);
                });
            }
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

    function _formatDate(dateStr) {
        if (!dateStr) return '';
        var date = new Date(dateStr);
        if (Number.isNaN(date.getTime())) return String(dateStr).slice(0, 19);
        var d = String(date.getDate()).padStart(2, '0');
        var m = String(date.getMonth() + 1).padStart(2, '0');
        var y = date.getFullYear();
        var hh = String(date.getHours()).padStart(2, '0');
        var mm = String(date.getMinutes()).padStart(2, '0');
        return d + '.' + m + '.' + y + ' ' + hh + ':' + mm;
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
        _loadShowcase();
    }

    function _openSession(id) {
        window._pendingSessionId = id;
        NexusApp.navigate('chat');
    }

    function _esc(str) {
        return String(str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    return { render: render, openSession: _openSession };
})();
