/**
 * @module soul | Soul & memory: core memory CRUD, personality traits, mood/sentiment, reflections
 * @screen hub (Данные)
 * @api GET /api/core-memory, PUT/DELETE /api/core-memory/:section/:key, POST /api/core-memory/:section/:key/pin,
 *          GET /api/soul, GET /api/mood, GET /api/soul/reflections, POST /api/soul/reflect
 * @deps nx-utils, nx-api
 */
window.NexusSoul = (function() {
    'use strict';

    var _container = null;
    var _currentTab = 'core-memory';

    function _toast(text) {
        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast(text);
    }

    function _timeAgo(isoStr) {
        if (!isoStr) return '\u2014';
        var now = new Date();
        var date = new Date(isoStr);
        var diff = Math.floor((now - date) / 1000);
        if (diff < 60) return 'только что';
        if (diff < 3600) return Math.floor(diff / 60) + ' мин назад';
        if (diff < 86400) return Math.floor(diff / 3600) + ' ч назад';
        if (diff < 172800) return 'вчера';
        return date.toLocaleDateString('ru-RU');
    }

    function _createCard(title, extraClass) {
        var card = NX.el('div', 'card' + (extraClass ? ' ' + extraClass : ''));
        var header = NX.el('div', 'card-header');
        var h3 = NX.el('h3');
        h3.textContent = title;
        header.appendChild(h3);
        card.appendChild(header);
        var body = NX.el('div', 'card-body');
        card.appendChild(body);
        return { card: card, header: header, body: body };
    }

    // ── Public entry ──────────────────────────────────────────────────────────

    function render(container) {
        _container = container;
        container.innerHTML = '';

        var header = NX.el('h2', 'section-title');
        header.textContent = '🧠 Душа и память';
        container.appendChild(header);

        var tabBar = NX.el('div', 'soul-tab-bar');
        var tabs = [
            { id: 'core-memory', label: 'Память' },
            { id: 'personality', label: 'Личность' },
            { id: 'rugad', label: 'RUGAD' },
            { id: 'sentiment', label: 'Настроение' },
            { id: 'reflections', label: 'Рефлексии' },
        ];
        tabs.forEach(function(t) {
            var btn = NX.el('button', 'soul-tab' + (t.id === _currentTab ? ' active' : ''));
            btn.textContent = t.label;
            btn.dataset.tab = t.id;
            btn.addEventListener('click', function() {
                _currentTab = t.id;
                tabBar.querySelectorAll('.soul-tab').forEach(function(b) { b.classList.remove('active'); });
                btn.classList.add('active');
                _renderTab(t.id);
            });
            tabBar.appendChild(btn);
        });
        container.appendChild(tabBar);

        var content = NX.el('div', 'soul-content');
        content.id = 'soul-content';
        container.appendChild(content);

        _renderTab(_currentTab);
    }

    function _renderTab(tabId) {
        var content = document.getElementById('soul-content');
        if (!content) return;
        content.innerHTML = '';
        switch (tabId) {
            case 'core-memory': _renderCoreMemory(content); break;
            case 'personality': _renderPersonality(content); break;
            case 'rugad':       _renderRugad(content); break;
            case 'sentiment':   _renderSentiment(content); break;
            case 'reflections': _renderReflections(content); break;
        }
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 1: Core Memory
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderCoreMemory(root) {
        root.innerHTML = NX.loading();

        var data;
        try {
            data = await NexusAPI.get('/api/core-memory');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">Не удалось загрузить память: ' + NX.esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';

        var searchRow = NX.el('div', 'soul-search-row');
        var searchInput = NX.el('input', 'crud-input');
        searchInput.placeholder = 'Фильтр по ключу или значению...';
        searchRow.appendChild(searchInput);
        root.appendChild(searchRow);

        var sections = ['user_profile', 'agent_persona', 'current_goals'];
        var sectionLabels = {
            'user_profile': '👤 Профиль пользователя',
            'agent_persona': '🤖 Персона агента',
            'current_goals': '🎯 Текущие цели',
        };

        var cardsContainer = NX.el('div', 'soul-memory-sections');
        root.appendChild(cardsContainer);

        function renderSections(filter) {
            cardsContainer.innerHTML = '';
            var filterLower = (filter || '').toLowerCase();

            sections.forEach(function(section) {
                var entries = data[section] || [];
                var filtered = filterLower
                    ? entries.filter(function(e) {
                        return (e.key || '').toLowerCase().indexOf(filterLower) !== -1 ||
                               (e.value || '').toLowerCase().indexOf(filterLower) !== -1;
                    })
                    : entries;

                var card = _createCard(sectionLabels[section] || section, 'soul-memory-card');

                var countBadge = NX.el('span', 'soul-count-badge');
                countBadge.textContent = entries.length;
                card.header.appendChild(countBadge);

                var addBtn = NX.el('button', 'crud-add-btn');
                addBtn.textContent = '+';
                addBtn.title = 'Добавить';
                addBtn.addEventListener('click', function() {
                    _showAddMemoryForm(card.body, section, function() { _reloadCoreMemory(root); });
                });
                card.header.appendChild(addBtn);

                if (filtered.length === 0) {
                    var empty = NX.el('div', 'text-muted');
                    empty.style.padding = '12px 0';
                    empty.textContent = filterLower ? 'Ничего не найдено' : 'Пусто';
                    card.body.appendChild(empty);
                } else {
                    var list = NX.el('div', 'soul-memory-list');
                    filtered.forEach(function(entry) {
                        list.appendChild(_createMemoryItem(entry, section, function() { _reloadCoreMemory(root); }));
                    });
                    card.body.appendChild(list);
                }

                cardsContainer.appendChild(card.card);
            });
        }

        renderSections('');

        searchInput.addEventListener('input', NX.debounce(function() {
            renderSections(searchInput.value.trim());
        }, 200));
    }

    function _createMemoryItem(entry, section, onRefresh) {
        var item = NX.el('div', 'soul-memory-item' + (entry.pinned ? ' pinned' : ''));

        var mainRow = NX.el('div', 'soul-memory-main');

        var pinIcon = NX.el('span', 'soul-pin-icon');
        pinIcon.textContent = entry.pinned ? '📌' : '';
        pinIcon.title = entry.pinned ? 'Закреплено' : '';
        mainRow.appendChild(pinIcon);

        var keyEl = NX.el('span', 'soul-memory-key');
        keyEl.textContent = entry.key;
        mainRow.appendChild(keyEl);

        var valueEl = NX.el('span', 'soul-memory-value');
        valueEl.textContent = entry.value;
        mainRow.appendChild(valueEl);

        var actions = NX.el('div', 'soul-memory-actions');

        var pinBtn = NX.el('button', 'soul-action-btn');
        pinBtn.title = entry.pinned ? 'Открепить' : 'Закрепить';
        pinBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="' + (entry.pinned ? 'currentColor' : 'none') + '" stroke="currentColor" stroke-width="2"><path d="M12 2L15.09 8.26L22 9.27L17 14.14L18.18 21.02L12 17.77L5.82 21.02L7 14.14L2 9.27L8.91 8.26L12 2Z"/></svg>';
        pinBtn.addEventListener('click', async function() {
            try {
                await NexusAPI.post('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(entry.key) + '/pin', { pinned: !entry.pinned });
                onRefresh();
            } catch (e) { _toast('Ошибка: ' + e.message); }
        });
        actions.appendChild(pinBtn);

        var editBtn = NX.el('button', 'soul-action-btn');
        editBtn.title = 'Редактировать';
        editBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>';
        editBtn.addEventListener('click', function() { _showEditMemoryForm(item, entry, section, onRefresh); });
        actions.appendChild(editBtn);

        var delBtn = NX.el('button', 'soul-action-btn soul-action-danger');
        delBtn.title = 'Удалить';
        delBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>';
        delBtn.addEventListener('click', async function() {
            if (!confirm('Удалить "' + entry.key + '"?')) return;
            try {
                await NexusAPI.httpDelete('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(entry.key));
                _toast('Удалено: ' + entry.key);
                onRefresh();
            } catch (e) { _toast('Ошибка удаления: ' + e.message); }
        });
        actions.appendChild(delBtn);

        mainRow.appendChild(actions);
        item.appendChild(mainRow);

        var meta = NX.el('div', 'soul-memory-meta');
        var confidence = entry.confidence != null ? (entry.confidence * 100).toFixed(0) + '%' : '—';
        meta.innerHTML =
            '<span class="soul-meta-item" title="Источник">' + NX.esc(entry.source || 'unknown') + '</span>' +
            '<span class="soul-meta-item" title="Уверенность">' + confidence + '</span>' +
            '<span class="soul-meta-item" title="Создано">' + _timeAgo(entry.created_at) + '</span>';
        item.appendChild(meta);

        return item;
    }

    function _showAddMemoryForm(bodyEl, section, onRefresh) {
        if (bodyEl.querySelector('.soul-inline-form')) return;

        var form = NX.el('div', 'soul-inline-form');

        var keyInput = NX.el('input', 'crud-input');
        keyInput.placeholder = 'Ключ';
        keyInput.maxLength = 200;

        var valueInput = NX.el('textarea', 'crud-input');
        valueInput.placeholder = 'Значение';
        valueInput.maxLength = 2000;
        valueInput.style.minHeight = '60px';
        valueInput.style.resize = 'vertical';

        var actionsEl = NX.el('div', 'crud-form-actions');

        var saveBtn = NX.el('button', 'crud-btn-submit');
        saveBtn.textContent = 'Сохранить';
        saveBtn.addEventListener('click', async function() {
            var key = keyInput.value.trim();
            var value = valueInput.value.trim();
            if (!key || !value) { _toast('Ключ и значение обязательны'); return; }
            saveBtn.disabled = true;
            try {
                await NexusAPI.put('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(key), { value: value });
                _toast('Запомнено: ' + key);
                onRefresh();
            } catch (e) {
                _toast('Ошибка: ' + e.message);
                saveBtn.disabled = false;
            }
        });

        var cancelBtn = NX.el('button', 'crud-btn-cancel');
        cancelBtn.textContent = 'Отмена';
        cancelBtn.addEventListener('click', function() { form.remove(); });

        actionsEl.appendChild(saveBtn);
        actionsEl.appendChild(cancelBtn);
        form.appendChild(keyInput);
        form.appendChild(valueInput);
        form.appendChild(actionsEl);
        bodyEl.insertBefore(form, bodyEl.firstChild);
        keyInput.focus();
    }

    function _showEditMemoryForm(itemEl, entry, section, onRefresh) {
        var form = NX.el('div', 'soul-inline-form');

        var keyLabel = NX.el('div', 'soul-memory-key');
        keyLabel.textContent = entry.key;
        keyLabel.style.marginBottom = '6px';

        var valueInput = NX.el('textarea', 'crud-input');
        valueInput.value = entry.value;
        valueInput.style.minHeight = '60px';
        valueInput.style.resize = 'vertical';

        var actionsEl = NX.el('div', 'crud-form-actions');

        var saveBtn = NX.el('button', 'crud-btn-submit');
        saveBtn.textContent = 'Сохранить';
        saveBtn.addEventListener('click', async function() {
            var value = valueInput.value.trim();
            if (!value) { _toast('Значение обязательно'); return; }
            saveBtn.disabled = true;
            try {
                await NexusAPI.put('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(entry.key), { value: value });
                _toast('Обновлено: ' + entry.key);
                onRefresh();
            } catch (e) {
                _toast('Ошибка: ' + e.message);
                saveBtn.disabled = false;
            }
        });

        var cancelBtn = NX.el('button', 'crud-btn-cancel');
        cancelBtn.textContent = 'Отмена';
        cancelBtn.addEventListener('click', function() { onRefresh(); });

        actionsEl.appendChild(saveBtn);
        actionsEl.appendChild(cancelBtn);
        form.appendChild(keyLabel);
        form.appendChild(valueInput);
        form.appendChild(actionsEl);
        itemEl.innerHTML = '';
        itemEl.appendChild(form);
        valueInput.focus();
    }

    function _reloadCoreMemory(root) {
        _renderCoreMemory(root);
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 2: Personality
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderPersonality(root) {
        root.innerHTML = NX.loading();

        var soulData;
        try {
            soulData = await NexusAPI.get('/api/soul');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">Не удалось загрузить: ' + NX.esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';
        var config = soulData.config || {};
        var relationship = soulData.relationship || {};

        // Identity card
        var idCard = _createCard('Личность', 'soul-identity-card');
        var identity = config.identity || {};
        idCard.body.innerHTML =
            '<div class="soul-identity-row">' +
                '<div class="soul-avatar-ring"><span class="soul-avatar-letter">' + NX.esc((identity.name || 'N').charAt(0)) + '</span></div>' +
                '<div class="soul-identity-info">' +
                    '<div class="soul-identity-name">' + NX.esc(identity.name || 'NEXUS') + '</div>' +
                    '<div class="soul-identity-role">' + NX.esc(identity.role || '') + '</div>' +
                    '<div class="soul-identity-trait">' + NX.esc(identity.core_trait || '') + '</div>' +
                '</div>' +
            '</div>';
        root.appendChild(idCard.card);

        // Communication traits
        var commCard = _createCard('Стиль общения', 'soul-comm-card');
        var comm = config.communication || {};
        var traits = [
            { key: 'formality', label: 'Формальность', color: '#7c5dfa' },
            { key: 'verbosity', label: 'Многословность', color: '#00e5c8' },
            { key: 'humor', label: 'Юмор', color: '#f0a030' },
            { key: 'empathy', label: 'Эмпатия', color: '#ff4466' },
            { key: 'directness', label: 'Прямота', color: '#00d4ff' },
        ];

        var traitsGrid = NX.el('div', 'soul-traits-grid');
        traits.forEach(function(t) {
            var val = comm[t.key] != null ? comm[t.key] : 0.5;
            var pct = Math.round(val * 100);
            var traitEl = NX.el('div', 'soul-trait');
            traitEl.innerHTML =
                '<div class="soul-trait-header">' +
                    '<span class="soul-trait-label">' + t.label + '</span>' +
                    '<span class="soul-trait-value">' + pct + '%</span>' +
                '</div>' +
                '<div class="soul-trait-bar">' +
                    '<div class="soul-trait-fill" style="width:' + pct + '%;background:' + t.color + ';box-shadow:0 0 8px ' + t.color + '40"></div>' +
                '</div>';
            traitsGrid.appendChild(traitEl);
        });
        commCard.body.appendChild(traitsGrid);
        root.appendChild(commCard.card);

        // Values
        var values = config.values || [];
        if (values.length) {
            var valCard = _createCard('Ценности', 'soul-values-card');
            var valList = NX.el('div', 'soul-values-list');
            values.forEach(function(v) {
                var tag = NX.el('div', 'soul-value-tag');
                if (typeof v === 'object') {
                    var name = Object.keys(v)[0];
                    tag.innerHTML = '<span class="soul-value-name">' + NX.esc(name) + '</span><span class="soul-value-desc">' + NX.esc(v[name]) + '</span>';
                } else {
                    tag.textContent = v;
                }
                valList.appendChild(tag);
            });
            valCard.body.appendChild(valList);
            root.appendChild(valCard.card);
        }

        // Relationship
        var relCard = _createCard('Отношения', 'soul-rel-card');
        var trust = relationship.trust_level != null ? relationship.trust_level : 0.5;
        var familiarity = relationship.familiarity != null ? relationship.familiarity : 0;
        var totalMsgs = relationship.total_messages || 0;
        var totalSessions = relationship.total_sessions || 0;
        var topics = {};
        try { topics = JSON.parse(relationship.topics_json || '{}'); } catch(e) {}

        relCard.body.innerHTML =
            '<div class="soul-rel-stats">' +
                '<div class="soul-rel-stat">' +
                    '<div class="soul-rel-stat-value soul-glow-accent">' + (trust * 100).toFixed(0) + '%</div>' +
                    '<div class="soul-rel-stat-label">Доверие</div>' +
                    '<div class="soul-trait-bar" style="margin-top:6px"><div class="soul-trait-fill" style="width:' + (trust * 100) + '%;background:var(--accent);box-shadow:0 0 8px var(--accent-glow)"></div></div>' +
                '</div>' +
                '<div class="soul-rel-stat">' +
                    '<div class="soul-rel-stat-value soul-glow-purple">' + (familiarity * 100).toFixed(0) + '%</div>' +
                    '<div class="soul-rel-stat-label">Знакомство</div>' +
                    '<div class="soul-trait-bar" style="margin-top:6px"><div class="soul-trait-fill" style="width:' + (familiarity * 100) + '%;background:var(--purple);box-shadow:0 0 8px var(--purple-glow)"></div></div>' +
                '</div>' +
                '<div class="soul-rel-stat"><div class="soul-rel-stat-value">' + totalMsgs.toLocaleString('ru-RU') + '</div><div class="soul-rel-stat-label">Сообщений</div></div>' +
                '<div class="soul-rel-stat"><div class="soul-rel-stat-value">' + totalSessions + '</div><div class="soul-rel-stat-label">Сессий</div></div>' +
            '</div>';

        var topicEntries = Object.entries(topics).sort(function(a, b) { return b[1] - a[1]; }).slice(0, 8);
        if (topicEntries.length) {
            var topicsEl = NX.el('div', 'soul-topics');
            topicsEl.innerHTML = '<div class="soul-topics-title">Частые темы</div>';
            var topicsList = NX.el('div', 'soul-topics-list');
            topicEntries.forEach(function(pair) {
                var chip = NX.el('span', 'soul-topic-chip');
                chip.innerHTML = NX.esc(pair[0]) + ' <span class="soul-topic-count">' + pair[1] + '</span>';
                topicsList.appendChild(chip);
            });
            topicsEl.appendChild(topicsList);
            relCard.body.appendChild(topicsEl);
        }

        root.appendChild(relCard.card);
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 3: Sentiment / Mood History
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderSentiment(root) {
        root.innerHTML = NX.loading();

        var moodData;
        try {
            moodData = await NexusAPI.get('/api/mood?days=30');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">Не удалось загрузить: ' + NX.esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';
        var entries = moodData.entries || [];

        var chartCard = _createCard('График настроения (30 дней)');
        var chartWrap = NX.el('div', 'soul-chart-wrap');

        if (entries.length === 0) {
            chartWrap.innerHTML = '<div class="text-muted" style="padding:30px 0;text-align:center">Нет данных о настроении</div>';
        } else {
            _renderMoodChart(chartWrap, entries);
        }

        chartCard.body.appendChild(chartWrap);
        root.appendChild(chartCard.card);

        if (entries.length > 0) {
            var statsCard = _createCard('Статистика');
            var scores = entries.map(function(e) { return e.score; });
            var avg = scores.reduce(function(a, b) { return a + b; }, 0) / scores.length;
            var max = Math.max.apply(null, scores);
            var min = Math.min.apply(null, scores);

            statsCard.body.innerHTML =
                '<div class="soul-sentiment-stats">' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value">' + avg.toFixed(1) + '</div><div class="soul-rel-stat-label">Среднее</div></div>' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value soul-glow-accent">' + max + '</div><div class="soul-rel-stat-label">Максимум</div></div>' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value" style="color:var(--red)">' + min + '</div><div class="soul-rel-stat-label">Минимум</div></div>' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value">' + entries.length + '</div><div class="soul-rel-stat-label">Записей</div></div>' +
                '</div>';
            root.appendChild(statsCard.card);

            var listCard = _createCard('Последние записи');
            var list = NX.el('div', 'soul-mood-list');
            entries.slice(0, 15).forEach(function(e) {
                var row = NX.el('div', 'soul-mood-entry');
                var scoreEmoji = e.score >= 4 ? '😊' : e.score >= 3 ? '😐' : '😞';
                row.innerHTML =
                    '<span class="soul-mood-entry-emoji">' + scoreEmoji + '</span>' +
                    '<span class="soul-mood-entry-score">' + e.score + '/5</span>' +
                    '<span class="soul-mood-entry-note">' + NX.esc(e.note || '') + '</span>' +
                    '<span class="soul-mood-entry-time">' + _timeAgo(e.created_at) + '</span>';
                list.appendChild(row);
            });
            listCard.body.appendChild(list);
            root.appendChild(listCard.card);
        }
    }

    function _renderMoodChart(container, entries) {
        var width = 600, height = 200, padX = 40, padY = 20;
        var chartW = width - padX * 2, chartH = height - padY * 2;

        var sorted = entries.slice().sort(function(a, b) { return new Date(a.created_at) - new Date(b.created_at); });

        if (sorted.length < 2) {
            container.innerHTML = '<div class="text-muted" style="padding:30px 0;text-align:center">Недостаточно данных для графика</div>';
            return;
        }

        var minDate = new Date(sorted[0].created_at).getTime();
        var maxDate = new Date(sorted[sorted.length - 1].created_at).getTime();
        var dateRange = maxDate - minDate || 1;

        var points = sorted.map(function(e) {
            var x = padX + ((new Date(e.created_at).getTime() - minDate) / dateRange) * chartW;
            var y = padY + chartH - ((e.score - 1) / 4) * chartH;
            return { x: x, y: y, score: e.score, date: e.created_at };
        });

        var pathD = points.map(function(p, i) {
            return (i === 0 ? 'M' : 'L') + p.x.toFixed(1) + ',' + p.y.toFixed(1);
        }).join(' ');

        var areaD = pathD +
            ' L' + points[points.length - 1].x.toFixed(1) + ',' + (padY + chartH) +
            ' L' + points[0].x.toFixed(1) + ',' + (padY + chartH) + ' Z';

        var gridLines = '';
        for (var i = 1; i <= 5; i++) {
            var gy = padY + chartH - ((i - 1) / 4) * chartH;
            gridLines += '<line x1="' + padX + '" y1="' + gy.toFixed(1) + '" x2="' + (width - padX) + '" y2="' + gy.toFixed(1) + '" stroke="rgba(255,255,255,0.05)" stroke-width="1"/>';
            gridLines += '<text x="' + (padX - 8) + '" y="' + (gy + 4).toFixed(1) + '" fill="rgba(255,255,255,0.3)" font-size="10" text-anchor="end">' + i + '</text>';
        }

        var dots = points.map(function(p) {
            var color = p.score >= 4 ? '#00e5c8' : p.score >= 3 ? '#f0a030' : '#ff4466';
            return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="4" fill="' + color + '" stroke="rgba(0,0,0,0.3)" stroke-width="1">' +
                '<title>' + new Date(p.date).toLocaleDateString('ru-RU') + ': ' + p.score + '/5</title></circle>';
        }).join('');

        container.innerHTML = '<svg class="soul-mood-svg" viewBox="0 0 ' + width + ' ' + height + '" preserveAspectRatio="xMidYMid meet">' +
            '<defs>' +
                '<linearGradient id="mood-area-grad" x1="0" y1="0" x2="0" y2="1">' +
                    '<stop offset="0%" stop-color="rgba(0,229,200,0.2)"/>' +
                    '<stop offset="100%" stop-color="rgba(0,229,200,0)"/>' +
                '</linearGradient>' +
                '<filter id="mood-glow"><feGaussianBlur stdDeviation="3" result="glow"/><feMerge><feMergeNode in="glow"/><feMergeNode in="SourceGraphic"/></feMerge></filter>' +
            '</defs>' +
            gridLines +
            '<path d="' + areaD + '" fill="url(#mood-area-grad)"/>' +
            '<path d="' + pathD + '" fill="none" stroke="var(--accent)" stroke-width="2" filter="url(#mood-glow)"/>' +
            dots +
            '</svg>';
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 4: Reflections
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderReflections(root) {
        root.innerHTML = NX.loading();

        var results;
        try {
            results = await Promise.all([
                NexusAPI.get('/api/soul/reflections'),
                NexusAPI.get('/api/soul'),
            ]);
        } catch (e) {
            root.innerHTML = '<div class="soul-error">Не удалось загрузить: ' + NX.esc(e.message) + '</div>';
            return;
        }

        var reflections = (results[0] && results[0].reflections) || [];
        var soulData = results[1] || {};
        var config = soulData.config || {};
        var selfNotes = config.self_notes || [];

        root.innerHTML = '';

        if (selfNotes.length > 0) {
            var notesCard = _createCard('Активные наблюдения', 'soul-notes-card');
            var notesList = NX.el('div', 'soul-reflections-list');
            selfNotes.forEach(function(note, idx) {
                var row = NX.el('div', 'soul-reflection-item soul-note-active');
                row.innerHTML =
                    '<div class="soul-reflection-num">' + (idx + 1) + '</div>' +
                    '<div class="soul-reflection-text">' + NX.esc(note) + '</div>';
                notesList.appendChild(row);
            });
            notesCard.body.appendChild(notesList);
            root.appendChild(notesCard.card);
        }

        var triggerCard = _createCard('Запуск рефлексии');
        var triggerInfo = NX.el('div', 'soul-trigger-info');
        triggerInfo.innerHTML = '<p class="text-muted">Запустить ночную саморефлексию NEXUS. Анализирует дневную статистику и генерирует наблюдения.</p>';
        var triggerBtn = NX.el('button', 'crud-btn-submit');
        triggerBtn.style.marginTop = '8px';
        triggerBtn.textContent = 'Запустить рефлексию';
        var triggerResult = NX.el('div', 'soul-trigger-result');

        triggerBtn.addEventListener('click', async function() {
            triggerBtn.disabled = true;
            triggerBtn.textContent = 'Рефлексия...';
            triggerResult.innerHTML = NX.loading();
            try {
                var result = await NexusAPI.post('/api/soul/reflect');
                var obs = result.observations || [];
                if (obs.length === 0) {
                    triggerResult.innerHTML = '<div class="text-muted" style="margin-top:10px">Нет новых наблюдений</div>';
                } else {
                    triggerResult.innerHTML = '<div class="soul-trigger-observations">' +
                        obs.map(function(o) { return '<div class="soul-observation">' + NX.esc(o) + '</div>'; }).join('') +
                        '</div>';
                    _toast('Рефлексия завершена');
                }
            } catch (e) {
                triggerResult.innerHTML = '<div class="soul-error">Ошибка: ' + NX.esc(e.message) + '</div>';
            }
            triggerBtn.disabled = false;
            triggerBtn.textContent = 'Запустить рефлексию';
        });

        triggerCard.body.appendChild(triggerInfo);
        triggerCard.body.appendChild(triggerBtn);
        triggerCard.body.appendChild(triggerResult);
        root.appendChild(triggerCard.card);

        var histCard = _createCard('История рефлексий', 'soul-reflections-hist-card');
        if (reflections.length === 0) {
            histCard.body.innerHTML = '<div class="text-muted" style="padding:12px 0">Рефлексий пока нет</div>';
        } else {
            var rList = NX.el('div', 'soul-reflections-list');
            reflections.forEach(function(r) {
                var item = NX.el('div', 'soul-reflection-item');

                var header = NX.el('div', 'soul-reflection-header');
                var typeBadge = NX.el('span', 'soul-reflection-type');
                typeBadge.textContent = r.type || 'nightly';
                var dateEl = NX.el('span', 'soul-reflection-date');
                dateEl.textContent = _timeAgo(r.created_at);
                header.appendChild(typeBadge);
                header.appendChild(dateEl);

                var content = NX.el('div', 'soul-reflection-content');
                var lines = (r.content || '').split('\n').filter(function(l) { return l.trim(); });
                lines.forEach(function(line) {
                    var p = NX.el('p');
                    p.textContent = line;
                    content.appendChild(p);
                });

                item.appendChild(header);
                item.appendChild(content);
                rList.appendChild(item);
            });
            histCard.body.appendChild(rList);
        }
        root.appendChild(histCard.card);

        var lastReflection = config.last_reflection;
        if (lastReflection) {
            var infoEl = NX.el('div', 'soul-last-reflection-info');
            infoEl.textContent = 'Последняя рефлексия: ' + _timeAgo(lastReflection);
            root.appendChild(infoEl);
        }
    }

    async function _renderRugad(root) {
        root.innerHTML = NX.loading();

        var data;
        try {
            data = await NexusAPI.get('/api/rugad');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">Failed to load RUGAD: ' + NX.esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';

        var config = data.config || {};
        var analysis = data.last_analysis || {};
        var identity = config.identity || {};
        var signals = analysis.signals || [];
        var suggestions = analysis.suggestions || [];
        var rules = config.operating_rules || [];
        var mode = analysis.mode || 'calm';

        var statusCard = _createCard('RUGAD Status', 'soul-identity-card');
        statusCard.body.innerHTML =
            '<div class="soul-identity-row">' +
                '<div class="soul-avatar-ring"><span class="soul-avatar-letter">' + NX.esc((identity.name || 'R').charAt(0)) + '</span></div>' +
                '<div class="soul-identity-info">' +
                    '<div class="soul-identity-name">' + NX.esc(identity.name || 'RUGAD') + '</div>' +
                    '<div class="soul-identity-role">' + NX.esc(identity.role || '') + '</div>' +
                    '<div class="soul-identity-trait">Mode: ' + NX.esc(mode) + '</div>' +
                '</div>' +
            '</div>';
        root.appendChild(statusCard.card);

        if (config.mission) {
            var missionCard = _createCard('Mission');
            var mission = NX.el('div', 'text-muted');
            mission.textContent = config.mission;
            missionCard.body.appendChild(mission);
            root.appendChild(missionCard.card);
        }

        var signalsCard = _createCard('Signals');
        if (signals.length === 0) {
            signalsCard.body.innerHTML = '<div class="text-muted" style="padding:12px 0">No active signals</div>';
        } else {
            var signalsList = NX.el('div', 'soul-reflections-list');
            signals.forEach(function(signal, idx) {
                var row = NX.el('div', 'soul-reflection-item');
                var evidence = (signal.evidence || []).join(', ');
                row.innerHTML =
                    '<div class="soul-reflection-num">' + (idx + 1) + '</div>' +
                    '<div class="soul-reflection-text"><strong>' + NX.esc((signal.kind || 'signal') + ' / ' + (signal.severity || 'low')) + '</strong><br>' +
                    NX.esc(signal.message || '') +
                    (evidence ? '<div class="text-muted" style="margin-top:6px">Evidence: ' + NX.esc(evidence) + '</div>' : '') +
                    '</div>';
                signalsList.appendChild(row);
            });
            signalsCard.body.appendChild(signalsList);
        }
        root.appendChild(signalsCard.card);

        var suggestionsCard = _createCard('Suggestions');
        if (suggestions.length === 0) {
            suggestionsCard.body.innerHTML = '<div class="text-muted" style="padding:12px 0">No suggestions yet</div>';
        } else {
            var suggList = NX.el('div', 'soul-reflections-list');
            suggestions.forEach(function(item, idx) {
                var row = NX.el('div', 'soul-reflection-item soul-note-active');
                row.innerHTML =
                    '<div class="soul-reflection-num">' + (idx + 1) + '</div>' +
                    '<div class="soul-reflection-text">' + NX.esc(item) + '</div>';
                suggList.appendChild(row);
            });
            suggestionsCard.body.appendChild(suggList);
        }
        root.appendChild(suggestionsCard.card);

        if (rules.length > 0) {
            var rulesCard = _createCard('Operating Rules');
            var rulesList = NX.el('div', 'soul-reflections-list');
            rules.forEach(function(rule, idx) {
                var row = NX.el('div', 'soul-reflection-item');
                row.innerHTML =
                    '<div class="soul-reflection-num">' + (idx + 1) + '</div>' +
                    '<div class="soul-reflection-text">' + NX.esc(rule) + '</div>';
                rulesList.appendChild(row);
            });
            rulesCard.body.appendChild(rulesList);
            root.appendChild(rulesCard.card);
        }
    }

    return { render: render };
})();
