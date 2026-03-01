window.NexusSoul = (function() {
    'use strict';

    var _container = null;
    var _currentTab = 'core-memory';

    // ── Utilities ─────────────────────────────────────────────────────────────

    function _esc(str) {
        if (!str) return '';
        return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function _toast(text) {
        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast(text);
    }

    function _timeAgo(isoStr) {
        if (!isoStr) return '\u2014';
        var now = new Date();
        var date = new Date(isoStr);
        var diff = Math.floor((now - date) / 1000);
        if (diff < 60) return '\u0442\u043e\u043b\u044c\u043a\u043e \u0447\u0442\u043e';
        if (diff < 3600) return Math.floor(diff / 60) + ' \u043c\u0438\u043d \u043d\u0430\u0437\u0430\u0434';
        if (diff < 86400) return Math.floor(diff / 3600) + ' \u0447 \u043d\u0430\u0437\u0430\u0434';
        if (diff < 172800) return '\u0432\u0447\u0435\u0440\u0430';
        return date.toLocaleDateString('ru-RU');
    }

    function _createCard(title, extraClass) {
        var card = document.createElement('div');
        card.className = 'card' + (extraClass ? ' ' + extraClass : '');
        var header = document.createElement('div');
        header.className = 'card-header';
        var h3 = document.createElement('h3');
        h3.textContent = title;
        header.appendChild(h3);
        card.appendChild(header);
        var body = document.createElement('div');
        body.className = 'card-body';
        card.appendChild(body);
        return { card: card, header: header, body: body };
    }

    function _loading(el) {
        el.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
    }

    // ── Public entry ──────────────────────────────────────────────────────────

    function render(container) {
        _container = container;
        container.innerHTML = '';

        var header = document.createElement('h2');
        header.className = 'section-title';
        header.textContent = '\uD83E\uDDE0 \u0414\u0443\u0448\u0430 \u0438 \u043f\u0430\u043c\u044f\u0442\u044c';
        container.appendChild(header);

        // Tab bar
        var tabBar = document.createElement('div');
        tabBar.className = 'soul-tab-bar';
        var tabs = [
            { id: 'core-memory', label: '\u041f\u0430\u043c\u044f\u0442\u044c' },
            { id: 'personality', label: '\u041b\u0438\u0447\u043d\u043e\u0441\u0442\u044c' },
            { id: 'sentiment', label: '\u041d\u0430\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u0435' },
            { id: 'reflections', label: '\u0420\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u0438' },
        ];
        tabs.forEach(function(t) {
            var btn = document.createElement('button');
            btn.className = 'soul-tab' + (t.id === _currentTab ? ' active' : '');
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

        var content = document.createElement('div');
        content.id = 'soul-content';
        content.className = 'soul-content';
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
            case 'sentiment':   _renderSentiment(content); break;
            case 'reflections': _renderReflections(content); break;
        }
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 1: Core Memory
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderCoreMemory(root) {
        _loading(root);

        var data;
        try {
            data = await NexusAPI.get('/api/core-memory');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0437\u0430\u0433\u0440\u0443\u0437\u0438\u0442\u044c \u043f\u0430\u043c\u044f\u0442\u044c: ' + _esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';

        // Search bar
        var searchRow = document.createElement('div');
        searchRow.className = 'soul-search-row';
        var searchInput = document.createElement('input');
        searchInput.className = 'crud-input';
        searchInput.placeholder = '\u0424\u0438\u043b\u044c\u0442\u0440 \u043f\u043e \u043a\u043b\u044e\u0447\u0443 \u0438\u043b\u0438 \u0437\u043d\u0430\u0447\u0435\u043d\u0438\u044e...';
        searchRow.appendChild(searchInput);
        root.appendChild(searchRow);

        // Sections
        var sections = ['user_profile', 'agent_persona', 'current_goals'];
        var sectionLabels = {
            'user_profile': '\uD83D\uDC64 \u041f\u0440\u043e\u0444\u0438\u043b\u044c \u043f\u043e\u043b\u044c\u0437\u043e\u0432\u0430\u0442\u0435\u043b\u044f',
            'agent_persona': '\uD83E\uDD16 \u041f\u0435\u0440\u0441\u043e\u043d\u0430 \u0430\u0433\u0435\u043d\u0442\u0430',
            'current_goals': '\uD83C\uDFAF \u0422\u0435\u043a\u0443\u0449\u0438\u0435 \u0446\u0435\u043b\u0438',
        };

        var cardsContainer = document.createElement('div');
        cardsContainer.className = 'soul-memory-sections';
        root.appendChild(cardsContainer);

        function renderSections(filter) {
            cardsContainer.innerHTML = '';
            var filterLower = (filter || '').toLowerCase();

            sections.forEach(function(section) {
                var entries = data[section] || [];
                var filtered = entries;
                if (filterLower) {
                    filtered = entries.filter(function(e) {
                        return (e.key || '').toLowerCase().indexOf(filterLower) !== -1 ||
                               (e.value || '').toLowerCase().indexOf(filterLower) !== -1;
                    });
                }

                var card = _createCard(sectionLabels[section] || section, 'soul-memory-card');

                // Add button in header
                var addBtn = document.createElement('button');
                addBtn.className = 'crud-add-btn';
                addBtn.textContent = '+';
                addBtn.title = '\u0414\u043e\u0431\u0430\u0432\u0438\u0442\u044c';
                addBtn.addEventListener('click', function() {
                    _showAddMemoryForm(card.body, section, function() {
                        _reloadCoreMemory(root);
                    });
                });
                card.header.appendChild(addBtn);

                // Count badge
                var countBadge = document.createElement('span');
                countBadge.className = 'soul-count-badge';
                countBadge.textContent = entries.length;
                card.header.insertBefore(countBadge, addBtn);

                if (filtered.length === 0) {
                    var empty = document.createElement('div');
                    empty.className = 'text-muted';
                    empty.style.padding = '12px 0';
                    empty.textContent = filterLower ? '\u041d\u0438\u0447\u0435\u0433\u043e \u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e' : '\u041f\u0443\u0441\u0442\u043e';
                    card.body.appendChild(empty);
                } else {
                    var list = document.createElement('div');
                    list.className = 'soul-memory-list';
                    filtered.forEach(function(entry) {
                        list.appendChild(_createMemoryItem(entry, section, function() {
                            _reloadCoreMemory(root);
                        }));
                    });
                    card.body.appendChild(list);
                }

                cardsContainer.appendChild(card.card);
            });
        }

        renderSections('');

        var _debounce = null;
        searchInput.addEventListener('input', function() {
            if (_debounce) clearTimeout(_debounce);
            _debounce = setTimeout(function() {
                renderSections(searchInput.value.trim());
            }, 200);
        });
    }

    function _createMemoryItem(entry, section, onRefresh) {
        var item = document.createElement('div');
        item.className = 'soul-memory-item' + (entry.pinned ? ' pinned' : '');

        var mainRow = document.createElement('div');
        mainRow.className = 'soul-memory-main';

        // Pin indicator
        var pinIcon = document.createElement('span');
        pinIcon.className = 'soul-pin-icon';
        pinIcon.textContent = entry.pinned ? '\uD83D\uDCCC' : '';
        pinIcon.title = entry.pinned ? '\u0417\u0430\u043a\u0440\u0435\u043f\u043b\u0435\u043d\u043e' : '';
        mainRow.appendChild(pinIcon);

        // Key
        var keyEl = document.createElement('span');
        keyEl.className = 'soul-memory-key';
        keyEl.textContent = entry.key;
        mainRow.appendChild(keyEl);

        // Value
        var valueEl = document.createElement('span');
        valueEl.className = 'soul-memory-value';
        valueEl.textContent = entry.value;
        mainRow.appendChild(valueEl);

        // Actions
        var actions = document.createElement('div');
        actions.className = 'soul-memory-actions';

        // Pin/unpin button
        var pinBtn = document.createElement('button');
        pinBtn.className = 'soul-action-btn';
        pinBtn.title = entry.pinned ? '\u041e\u0442\u043a\u0440\u0435\u043f\u0438\u0442\u044c' : '\u0417\u0430\u043a\u0440\u0435\u043f\u0438\u0442\u044c';
        pinBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="' + (entry.pinned ? 'currentColor' : 'none') + '" stroke="currentColor" stroke-width="2"><path d="M12 2L15.09 8.26L22 9.27L17 14.14L18.18 21.02L12 17.77L5.82 21.02L7 14.14L2 9.27L8.91 8.26L12 2Z"/></svg>';
        pinBtn.addEventListener('click', async function() {
            try {
                await NexusAPI.post('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(entry.key) + '/pin', { pinned: !entry.pinned });
                onRefresh();
            } catch (e) {
                _toast('\u041e\u0448\u0438\u0431\u043a\u0430: ' + e.message);
            }
        });
        actions.appendChild(pinBtn);

        // Edit button
        var editBtn = document.createElement('button');
        editBtn.className = 'soul-action-btn';
        editBtn.title = '\u0420\u0435\u0434\u0430\u043a\u0442\u0438\u0440\u043e\u0432\u0430\u0442\u044c';
        editBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>';
        editBtn.addEventListener('click', function() {
            _showEditMemoryForm(item, entry, section, onRefresh);
        });
        actions.appendChild(editBtn);

        // Delete button
        var delBtn = document.createElement('button');
        delBtn.className = 'soul-action-btn soul-action-danger';
        delBtn.title = '\u0423\u0434\u0430\u043b\u0438\u0442\u044c';
        delBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>';
        delBtn.addEventListener('click', async function() {
            if (!confirm('\u0423\u0434\u0430\u043b\u0438\u0442\u044c "' + entry.key + '"?')) return;
            try {
                await NexusAPI.httpDelete('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(entry.key));
                _toast('\u0423\u0434\u0430\u043b\u0435\u043d\u043e: ' + entry.key);
                onRefresh();
            } catch (e) {
                _toast('\u041e\u0448\u0438\u0431\u043a\u0430 \u0443\u0434\u0430\u043b\u0435\u043d\u0438\u044f: ' + e.message);
            }
        });
        actions.appendChild(delBtn);

        mainRow.appendChild(actions);
        item.appendChild(mainRow);

        // Meta row
        var meta = document.createElement('div');
        meta.className = 'soul-memory-meta';
        var confidence = entry.confidence != null ? (entry.confidence * 100).toFixed(0) + '%' : '\u2014';
        meta.innerHTML =
            '<span class="soul-meta-item" title="\u0418\u0441\u0442\u043e\u0447\u043d\u0438\u043a">' + _esc(entry.source || 'unknown') + '</span>' +
            '<span class="soul-meta-item" title="\u0423\u0432\u0435\u0440\u0435\u043d\u043d\u043e\u0441\u0442\u044c">' + confidence + '</span>' +
            '<span class="soul-meta-item" title="\u0421\u043e\u0437\u0434\u0430\u043d\u043e">' + _timeAgo(entry.created_at) + '</span>';
        item.appendChild(meta);

        return item;
    }

    function _showAddMemoryForm(bodyEl, section, onRefresh) {
        // Check if form already exists
        if (bodyEl.querySelector('.soul-inline-form')) return;

        var form = document.createElement('div');
        form.className = 'soul-inline-form';

        var keyInput = document.createElement('input');
        keyInput.className = 'crud-input';
        keyInput.placeholder = '\u041a\u043b\u044e\u0447';
        keyInput.maxLength = 200;

        var valueInput = document.createElement('textarea');
        valueInput.className = 'crud-input';
        valueInput.placeholder = '\u0417\u043d\u0430\u0447\u0435\u043d\u0438\u0435';
        valueInput.maxLength = 2000;
        valueInput.style.minHeight = '60px';
        valueInput.style.resize = 'vertical';

        var actions = document.createElement('div');
        actions.className = 'crud-form-actions';

        var saveBtn = document.createElement('button');
        saveBtn.className = 'crud-btn-submit';
        saveBtn.textContent = '\u0421\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c';
        saveBtn.addEventListener('click', async function() {
            var key = keyInput.value.trim();
            var value = valueInput.value.trim();
            if (!key || !value) {
                _toast('\u041a\u043b\u044e\u0447 \u0438 \u0437\u043d\u0430\u0447\u0435\u043d\u0438\u0435 \u043e\u0431\u044f\u0437\u0430\u0442\u0435\u043b\u044c\u043d\u044b');
                return;
            }
            saveBtn.disabled = true;
            try {
                await NexusAPI.put('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(key), { value: value });
                _toast('\u0417\u0430\u043f\u043e\u043c\u043d\u0435\u043d\u043e: ' + key);
                onRefresh();
            } catch (e) {
                _toast('\u041e\u0448\u0438\u0431\u043a\u0430: ' + e.message);
                saveBtn.disabled = false;
            }
        });

        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'crud-btn-cancel';
        cancelBtn.textContent = '\u041e\u0442\u043c\u0435\u043d\u0430';
        cancelBtn.addEventListener('click', function() {
            form.remove();
        });

        actions.appendChild(saveBtn);
        actions.appendChild(cancelBtn);
        form.appendChild(keyInput);
        form.appendChild(valueInput);
        form.appendChild(actions);
        bodyEl.insertBefore(form, bodyEl.firstChild);
        keyInput.focus();
    }

    function _showEditMemoryForm(itemEl, entry, section, onRefresh) {
        // Replace item content with edit form
        var form = document.createElement('div');
        form.className = 'soul-inline-form';

        var keyLabel = document.createElement('div');
        keyLabel.className = 'soul-memory-key';
        keyLabel.textContent = entry.key;
        keyLabel.style.marginBottom = '6px';

        var valueInput = document.createElement('textarea');
        valueInput.className = 'crud-input';
        valueInput.value = entry.value;
        valueInput.style.minHeight = '60px';
        valueInput.style.resize = 'vertical';

        var actions = document.createElement('div');
        actions.className = 'crud-form-actions';

        var saveBtn = document.createElement('button');
        saveBtn.className = 'crud-btn-submit';
        saveBtn.textContent = '\u0421\u043e\u0445\u0440\u0430\u043d\u0438\u0442\u044c';
        saveBtn.addEventListener('click', async function() {
            var value = valueInput.value.trim();
            if (!value) {
                _toast('\u0417\u043d\u0430\u0447\u0435\u043d\u0438\u0435 \u043e\u0431\u044f\u0437\u0430\u0442\u0435\u043b\u044c\u043d\u043e');
                return;
            }
            saveBtn.disabled = true;
            try {
                await NexusAPI.put('/api/core-memory/' + encodeURIComponent(section) + '/' + encodeURIComponent(entry.key), { value: value });
                _toast('\u041e\u0431\u043d\u043e\u0432\u043b\u0435\u043d\u043e: ' + entry.key);
                onRefresh();
            } catch (e) {
                _toast('\u041e\u0448\u0438\u0431\u043a\u0430: ' + e.message);
                saveBtn.disabled = false;
            }
        });

        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'crud-btn-cancel';
        cancelBtn.textContent = '\u041e\u0442\u043c\u0435\u043d\u0430';
        cancelBtn.addEventListener('click', function() {
            onRefresh();
        });

        actions.appendChild(saveBtn);
        actions.appendChild(cancelBtn);
        form.appendChild(keyLabel);
        form.appendChild(valueInput);
        form.appendChild(actions);

        itemEl.innerHTML = '';
        itemEl.appendChild(form);
        valueInput.focus();
    }

    async function _reloadCoreMemory(root) {
        _renderCoreMemory(root);
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 2: Personality
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderPersonality(root) {
        _loading(root);

        var soulData;
        try {
            soulData = await NexusAPI.get('/api/soul');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0437\u0430\u0433\u0440\u0443\u0437\u0438\u0442\u044c: ' + _esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';
        var config = soulData.config || {};
        var relationship = soulData.relationship || {};

        // Identity card
        var idCard = _createCard('\u041b\u0438\u0447\u043d\u043e\u0441\u0442\u044c', 'soul-identity-card');
        var identity = config.identity || {};
        idCard.body.innerHTML =
            '<div class="soul-identity-row">' +
                '<div class="soul-avatar-ring"><span class="soul-avatar-letter">' + _esc((identity.name || 'N').charAt(0)) + '</span></div>' +
                '<div class="soul-identity-info">' +
                    '<div class="soul-identity-name">' + _esc(identity.name || 'NEXUS') + '</div>' +
                    '<div class="soul-identity-role">' + _esc(identity.role || '') + '</div>' +
                    '<div class="soul-identity-trait">' + _esc(identity.core_trait || '') + '</div>' +
                '</div>' +
            '</div>';
        root.appendChild(idCard.card);

        // Communication traits card
        var commCard = _createCard('\u0421\u0442\u0438\u043b\u044c \u043e\u0431\u0449\u0435\u043d\u0438\u044f', 'soul-comm-card');
        var comm = config.communication || {};
        var traits = [
            { key: 'formality', label: '\u0424\u043e\u0440\u043c\u0430\u043b\u044c\u043d\u043e\u0441\u0442\u044c', color: '#7c5dfa' },
            { key: 'verbosity', label: '\u041c\u043d\u043e\u0433\u043e\u0441\u043b\u043e\u0432\u043d\u043e\u0441\u0442\u044c', color: '#00e5c8' },
            { key: 'humor', label: '\u042e\u043c\u043e\u0440', color: '#f0a030' },
            { key: 'empathy', label: '\u042d\u043c\u043f\u0430\u0442\u0438\u044f', color: '#ff4466' },
            { key: 'directness', label: '\u041f\u0440\u044f\u043c\u043e\u0442\u0430', color: '#00d4ff' },
        ];

        var traitsGrid = document.createElement('div');
        traitsGrid.className = 'soul-traits-grid';
        traits.forEach(function(t) {
            var val = comm[t.key] != null ? comm[t.key] : 0.5;
            var pct = Math.round(val * 100);

            var traitEl = document.createElement('div');
            traitEl.className = 'soul-trait';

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

        // Values card
        var values = config.values || [];
        if (values.length) {
            var valCard = _createCard('\u0426\u0435\u043d\u043d\u043e\u0441\u0442\u0438', 'soul-values-card');
            var valList = document.createElement('div');
            valList.className = 'soul-values-list';
            values.forEach(function(v) {
                var tag = document.createElement('div');
                tag.className = 'soul-value-tag';
                if (typeof v === 'object') {
                    var name = Object.keys(v)[0];
                    tag.innerHTML = '<span class="soul-value-name">' + _esc(name) + '</span><span class="soul-value-desc">' + _esc(v[name]) + '</span>';
                } else {
                    tag.textContent = v;
                }
                valList.appendChild(tag);
            });
            valCard.body.appendChild(valList);
            root.appendChild(valCard.card);
        }

        // Relationship card
        var relCard = _createCard('\u041e\u0442\u043d\u043e\u0448\u0435\u043d\u0438\u044f', 'soul-rel-card');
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
                    '<div class="soul-rel-stat-label">\u0414\u043e\u0432\u0435\u0440\u0438\u0435</div>' +
                    '<div class="soul-trait-bar" style="margin-top:6px"><div class="soul-trait-fill" style="width:' + (trust * 100) + '%;background:var(--accent);box-shadow:0 0 8px var(--accent-glow)"></div></div>' +
                '</div>' +
                '<div class="soul-rel-stat">' +
                    '<div class="soul-rel-stat-value soul-glow-purple">' + (familiarity * 100).toFixed(0) + '%</div>' +
                    '<div class="soul-rel-stat-label">\u0417\u043d\u0430\u043a\u043e\u043c\u0441\u0442\u0432\u043e</div>' +
                    '<div class="soul-trait-bar" style="margin-top:6px"><div class="soul-trait-fill" style="width:' + (familiarity * 100) + '%;background:var(--purple);box-shadow:0 0 8px var(--purple-glow)"></div></div>' +
                '</div>' +
                '<div class="soul-rel-stat">' +
                    '<div class="soul-rel-stat-value">' + totalMsgs.toLocaleString('ru-RU') + '</div>' +
                    '<div class="soul-rel-stat-label">\u0421\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439</div>' +
                '</div>' +
                '<div class="soul-rel-stat">' +
                    '<div class="soul-rel-stat-value">' + totalSessions + '</div>' +
                    '<div class="soul-rel-stat-label">\u0421\u0435\u0441\u0441\u0438\u0439</div>' +
                '</div>' +
            '</div>';

        // Top topics
        var topicEntries = Object.entries(topics).sort(function(a, b) { return b[1] - a[1]; }).slice(0, 8);
        if (topicEntries.length) {
            var topicsEl = document.createElement('div');
            topicsEl.className = 'soul-topics';
            topicsEl.innerHTML = '<div class="soul-topics-title">\u0427\u0430\u0441\u0442\u044b\u0435 \u0442\u0435\u043c\u044b</div>';
            var topicsList = document.createElement('div');
            topicsList.className = 'soul-topics-list';
            topicEntries.forEach(function(pair) {
                var chip = document.createElement('span');
                chip.className = 'soul-topic-chip';
                chip.innerHTML = _esc(pair[0]) + ' <span class="soul-topic-count">' + pair[1] + '</span>';
                topicsList.appendChild(chip);
            });
            topicsEl.appendChild(topicsList);
            relCard.body.appendChild(topicsEl);
        }

        root.appendChild(relCard.card);

        // Mood trend
        var moodCard = _createCard('\u0422\u0440\u0435\u043d\u0434 \u043d\u0430\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u044f');
        var moodTrend = soulData.mood_trend != null ? soulData.mood_trend : 3.0;
        var moodEmoji = moodTrend >= 4 ? '\uD83D\uDE0A' : moodTrend >= 3 ? '\uD83D\uDE10' : '\uD83D\uDE1E';
        moodCard.body.innerHTML =
            '<div class="soul-mood-display">' +
                '<span class="soul-mood-emoji">' + moodEmoji + '</span>' +
                '<span class="soul-mood-score">' + moodTrend.toFixed(1) + ' / 5</span>' +
            '</div>' +
            '<div class="soul-trait-bar" style="margin-top:8px">' +
                '<div class="soul-trait-fill" style="width:' + (moodTrend / 5 * 100) + '%;background:linear-gradient(90deg, #ff4466, #f0a030, #00e5c8);box-shadow:0 0 10px rgba(0,229,200,0.3)"></div>' +
            '</div>';
        root.appendChild(moodCard.card);
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 3: Sentiment / Mood History
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderSentiment(root) {
        _loading(root);

        var moodData;
        try {
            moodData = await NexusAPI.get('/api/mood?days=30');
        } catch (e) {
            root.innerHTML = '<div class="soul-error">\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0437\u0430\u0433\u0440\u0443\u0437\u0438\u0442\u044c: ' + _esc(e.message) + '</div>';
            return;
        }

        root.innerHTML = '';
        var entries = moodData.entries || [];

        // Chart card
        var chartCard = _createCard('\u0413\u0440\u0430\u0444\u0438\u043a \u043d\u0430\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u044f (30 \u0434\u043d\u0435\u0439)');
        var chartWrap = document.createElement('div');
        chartWrap.className = 'soul-chart-wrap';

        if (entries.length === 0) {
            chartWrap.innerHTML = '<div class="text-muted" style="padding:30px 0;text-align:center">\u041d\u0435\u0442 \u0434\u0430\u043d\u043d\u044b\u0445 \u043e \u043d\u0430\u0441\u0442\u0440\u043e\u0435\u043d\u0438\u0438</div>';
        } else {
            _renderMoodChart(chartWrap, entries);
        }

        chartCard.body.appendChild(chartWrap);
        root.appendChild(chartCard.card);

        // Stats summary
        if (entries.length > 0) {
            var statsCard = _createCard('\u0421\u0442\u0430\u0442\u0438\u0441\u0442\u0438\u043a\u0430');
            var scores = entries.map(function(e) { return e.score; });
            var avg = scores.reduce(function(a, b) { return a + b; }, 0) / scores.length;
            var max = Math.max.apply(null, scores);
            var min = Math.min.apply(null, scores);

            statsCard.body.innerHTML =
                '<div class="soul-sentiment-stats">' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value">' + avg.toFixed(1) + '</div><div class="soul-rel-stat-label">\u0421\u0440\u0435\u0434\u043d\u0435\u0435</div></div>' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value soul-glow-accent">' + max + '</div><div class="soul-rel-stat-label">\u041c\u0430\u043a\u0441\u0438\u043c\u0443\u043c</div></div>' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value" style="color:var(--red)">' + min + '</div><div class="soul-rel-stat-label">\u041c\u0438\u043d\u0438\u043c\u0443\u043c</div></div>' +
                    '<div class="soul-rel-stat"><div class="soul-rel-stat-value">' + entries.length + '</div><div class="soul-rel-stat-label">\u0417\u0430\u043f\u0438\u0441\u0435\u0439</div></div>' +
                '</div>';
            root.appendChild(statsCard.card);
        }

        // Recent entries
        if (entries.length > 0) {
            var listCard = _createCard('\u041f\u043e\u0441\u043b\u0435\u0434\u043d\u0438\u0435 \u0437\u0430\u043f\u0438\u0441\u0438');
            var list = document.createElement('div');
            list.className = 'soul-mood-list';
            entries.slice(0, 15).forEach(function(e) {
                var row = document.createElement('div');
                row.className = 'soul-mood-entry';
                var scoreEmoji = e.score >= 4 ? '\uD83D\uDE0A' : e.score >= 3 ? '\uD83D\uDE10' : '\uD83D\uDE1E';
                row.innerHTML =
                    '<span class="soul-mood-entry-emoji">' + scoreEmoji + '</span>' +
                    '<span class="soul-mood-entry-score">' + e.score + '/5</span>' +
                    '<span class="soul-mood-entry-note">' + _esc(e.note || '') + '</span>' +
                    '<span class="soul-mood-entry-time">' + _timeAgo(e.created_at) + '</span>';
                list.appendChild(row);
            });
            listCard.body.appendChild(list);
            root.appendChild(listCard.card);
        }
    }

    function _renderMoodChart(container, entries) {
        // Simple SVG line chart
        var width = 600;
        var height = 200;
        var padX = 40;
        var padY = 20;
        var chartW = width - padX * 2;
        var chartH = height - padY * 2;

        // Sort by date ascending
        var sorted = entries.slice().sort(function(a, b) {
            return new Date(a.created_at) - new Date(b.created_at);
        });

        if (sorted.length < 2) {
            container.innerHTML = '<div class="text-muted" style="padding:30px 0;text-align:center">\u041d\u0435\u0434\u043e\u0441\u0442\u0430\u0442\u043e\u0447\u043d\u043e \u0434\u0430\u043d\u043d\u044b\u0445 \u0434\u043b\u044f \u0433\u0440\u0430\u0444\u0438\u043a\u0430</div>';
            return;
        }

        var minDate = new Date(sorted[0].created_at).getTime();
        var maxDate = new Date(sorted[sorted.length - 1].created_at).getTime();
        var dateRange = maxDate - minDate || 1;

        // Build points
        var points = sorted.map(function(e) {
            var x = padX + ((new Date(e.created_at).getTime() - minDate) / dateRange) * chartW;
            var y = padY + chartH - ((e.score - 1) / 4) * chartH;
            return { x: x, y: y, score: e.score, date: e.created_at };
        });

        var pathD = points.map(function(p, i) {
            return (i === 0 ? 'M' : 'L') + p.x.toFixed(1) + ',' + p.y.toFixed(1);
        }).join(' ');

        // Area fill
        var areaD = pathD +
            ' L' + points[points.length - 1].x.toFixed(1) + ',' + (padY + chartH) +
            ' L' + points[0].x.toFixed(1) + ',' + (padY + chartH) + ' Z';

        // Grid lines
        var gridLines = '';
        for (var i = 1; i <= 5; i++) {
            var gy = padY + chartH - ((i - 1) / 4) * chartH;
            gridLines += '<line x1="' + padX + '" y1="' + gy.toFixed(1) + '" x2="' + (width - padX) + '" y2="' + gy.toFixed(1) + '" stroke="rgba(255,255,255,0.05)" stroke-width="1"/>';
            gridLines += '<text x="' + (padX - 8) + '" y="' + (gy + 4).toFixed(1) + '" fill="rgba(255,255,255,0.3)" font-size="10" text-anchor="end">' + i + '</text>';
        }

        // Dots
        var dots = points.map(function(p) {
            var color = p.score >= 4 ? '#00e5c8' : p.score >= 3 ? '#f0a030' : '#ff4466';
            return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="4" fill="' + color + '" stroke="rgba(0,0,0,0.3)" stroke-width="1">' +
                '<title>' + new Date(p.date).toLocaleDateString('ru-RU') + ': ' + p.score + '/5</title></circle>';
        }).join('');

        var svg = '<svg class="soul-mood-svg" viewBox="0 0 ' + width + ' ' + height + '" preserveAspectRatio="xMidYMid meet">' +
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

        container.innerHTML = svg;
    }

    // ══════════════════════════════════════════════════════════════════════════
    // TAB 4: Reflections
    // ══════════════════════════════════════════════════════════════════════════

    async function _renderReflections(root) {
        _loading(root);

        var results;
        try {
            results = await Promise.all([
                NexusAPI.get('/api/soul/reflections'),
                NexusAPI.get('/api/soul'),
            ]);
        } catch (e) {
            root.innerHTML = '<div class="soul-error">\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u0437\u0430\u0433\u0440\u0443\u0437\u0438\u0442\u044c: ' + _esc(e.message) + '</div>';
            return;
        }

        var reflections = (results[0] && results[0].reflections) || [];
        var soulData = results[1] || {};
        var config = soulData.config || {};
        var selfNotes = config.self_notes || [];

        root.innerHTML = '';

        // Self-notes card (active observations in soul.yaml)
        if (selfNotes.length > 0) {
            var notesCard = _createCard('\u0410\u043a\u0442\u0438\u0432\u043d\u044b\u0435 \u043d\u0430\u0431\u043b\u044e\u0434\u0435\u043d\u0438\u044f', 'soul-notes-card');
            var notesList = document.createElement('div');
            notesList.className = 'soul-reflections-list';
            selfNotes.forEach(function(note, idx) {
                var row = document.createElement('div');
                row.className = 'soul-reflection-item soul-note-active';
                row.innerHTML =
                    '<div class="soul-reflection-num">' + (idx + 1) + '</div>' +
                    '<div class="soul-reflection-text">' + _esc(note) + '</div>';
                notesList.appendChild(row);
            });
            notesCard.body.appendChild(notesList);
            root.appendChild(notesCard.card);
        }

        // Trigger reflection button
        var triggerCard = _createCard('\u0417\u0430\u043f\u0443\u0441\u043a \u0440\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u0438');
        var triggerInfo = document.createElement('div');
        triggerInfo.className = 'soul-trigger-info';
        triggerInfo.innerHTML =
            '<p class="text-muted">\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c \u043d\u043e\u0447\u043d\u0443\u044e \u0441\u0430\u043c\u043e\u0440\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u044e NEXUS. \u0410\u043d\u0430\u043b\u0438\u0437\u0438\u0440\u0443\u0435\u0442 \u0434\u043d\u0435\u0432\u043d\u044e\u044e \u0441\u0442\u0430\u0442\u0438\u0441\u0442\u0438\u043a\u0443 \u0438 \u0433\u0435\u043d\u0435\u0440\u0438\u0440\u0443\u0435\u0442 \u043d\u0430\u0431\u043b\u044e\u0434\u0435\u043d\u0438\u044f.</p>';
        var triggerBtn = document.createElement('button');
        triggerBtn.className = 'crud-btn-submit';
        triggerBtn.style.marginTop = '8px';
        triggerBtn.textContent = '\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c \u0440\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u044e';
        var triggerResult = document.createElement('div');
        triggerResult.className = 'soul-trigger-result';
        triggerBtn.addEventListener('click', async function() {
            triggerBtn.disabled = true;
            triggerBtn.textContent = '\u0420\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u044f...';
            triggerResult.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
            try {
                var result = await NexusAPI.post('/api/soul/reflect');
                var obs = result.observations || [];
                if (obs.length === 0) {
                    triggerResult.innerHTML = '<div class="text-muted" style="margin-top:10px">\u041d\u0435\u0442 \u043d\u043e\u0432\u044b\u0445 \u043d\u0430\u0431\u043b\u044e\u0434\u0435\u043d\u0438\u0439</div>';
                } else {
                    triggerResult.innerHTML = '<div class="soul-trigger-observations">' +
                        obs.map(function(o) { return '<div class="soul-observation">' + _esc(o) + '</div>'; }).join('') +
                        '</div>';
                    _toast('\u0420\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u044f \u0437\u0430\u0432\u0435\u0440\u0448\u0435\u043d\u0430');
                }
            } catch (e) {
                triggerResult.innerHTML = '<div class="soul-error">\u041e\u0448\u0438\u0431\u043a\u0430: ' + _esc(e.message) + '</div>';
            }
            triggerBtn.disabled = false;
            triggerBtn.textContent = '\u0417\u0430\u043f\u0443\u0441\u0442\u0438\u0442\u044c \u0440\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u044e';
        });
        triggerCard.body.appendChild(triggerInfo);
        triggerCard.body.appendChild(triggerBtn);
        triggerCard.body.appendChild(triggerResult);
        root.appendChild(triggerCard.card);

        // Reflection history
        var histCard = _createCard('\u0418\u0441\u0442\u043e\u0440\u0438\u044f \u0440\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u0439', 'soul-reflections-hist-card');
        if (reflections.length === 0) {
            histCard.body.innerHTML = '<div class="text-muted" style="padding:12px 0">\u0420\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u0439 \u043f\u043e\u043a\u0430 \u043d\u0435\u0442</div>';
        } else {
            var rList = document.createElement('div');
            rList.className = 'soul-reflections-list';
            reflections.forEach(function(r) {
                var item = document.createElement('div');
                item.className = 'soul-reflection-item';

                var header = document.createElement('div');
                header.className = 'soul-reflection-header';
                var typeBadge = document.createElement('span');
                typeBadge.className = 'soul-reflection-type';
                typeBadge.textContent = r.type || 'nightly';
                var dateEl = document.createElement('span');
                dateEl.className = 'soul-reflection-date';
                dateEl.textContent = _timeAgo(r.created_at);
                header.appendChild(typeBadge);
                header.appendChild(dateEl);

                var content = document.createElement('div');
                content.className = 'soul-reflection-content';
                // Split by newlines for multi-observation reflections
                var lines = (r.content || '').split('\n').filter(function(l) { return l.trim(); });
                lines.forEach(function(line) {
                    var p = document.createElement('p');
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

        // Last reflection info
        var lastReflection = config.last_reflection;
        if (lastReflection) {
            var infoEl = document.createElement('div');
            infoEl.className = 'soul-last-reflection-info';
            infoEl.textContent = '\u041f\u043e\u0441\u043b\u0435\u0434\u043d\u044f\u044f \u0440\u0435\u0444\u043b\u0435\u043a\u0441\u0438\u044f: ' + _timeAgo(lastReflection);
            root.appendChild(infoEl);
        }
    }

    return { render: render };
})();
