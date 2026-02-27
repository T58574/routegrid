window.NexusDashboard = (function() {

    // ── Utility functions ──

    function timeAgo(isoStr) {
        if (!isoStr) return '—';
        const now = new Date();
        const date = new Date(isoStr);
        const diff = Math.floor((now - date) / 1000);
        if (diff < 60) return 'только что';
        if (diff < 3600) return Math.floor(diff / 60) + ' мин назад';
        if (diff < 86400) return Math.floor(diff / 3600) + ' ч назад';
        if (diff < 172800) return 'вчера';
        return date.toLocaleDateString('ru-RU');
    }

    function createCard(title) {
        const card = document.createElement('div');
        card.className = 'card';
        const header = document.createElement('div');
        header.className = 'card-header';
        const h3 = document.createElement('h3');
        h3.textContent = title;
        header.appendChild(h3);
        card.appendChild(header);
        const body = document.createElement('div');
        body.className = 'card-body';
        card.appendChild(body);
        return { card, header, body };
    }

    function createProgressBar(percent, thresholds) {
        const wrap = document.createElement('div');
        wrap.className = 'progress-bar';
        const fill = document.createElement('div');
        fill.className = 'progress-fill';
        if (thresholds) {
            fill.classList.add(percent >= 85 ? 'red' : percent >= 60 ? 'yellow' : 'green');
        } else {
            fill.classList.add('cyan');
        }
        fill.style.width = Math.min(percent, 100) + '%';
        wrap.appendChild(fill);
        return wrap;
    }

    function createToggle(enabled, onChange) {
        const label = document.createElement('label');
        label.className = 'toggle';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = enabled;
        input.addEventListener('change', function() { onChange(this.checked); });
        const slider = document.createElement('span');
        slider.className = 'toggle-slider';
        label.appendChild(input);
        label.appendChild(slider);
        return label;
    }

    function showLoading(body) {
        body.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
    }

    function showError(body, msg) {
        body.innerHTML = '<div class="error-msg">' + _escHtml(msg || 'Ошибка загрузки') + '</div>';
    }

    function showEmpty(body, msg) {
        body.innerHTML = '<div class="text-muted" style="padding:12px 0">' + msg + '</div>';
    }

    // ── Section renderers ──

    async function renderStatus(container) {
        container.innerHTML = '<h2 class="section-title">📊 Статус системы</h2><div class="cards-grid" id="status-grid"></div>';
        const grid = container.querySelector('#status-grid');

        // System card
        const sys = createCard('🖥 Система');
        showLoading(sys.body);
        grid.appendChild(sys.card);

        // Providers card
        const prov = createCard('🤖 Провайдеры');
        showLoading(prov.body);
        grid.appendChild(prov.card);

        try {
            const data = await NexusAPI.get('/api/status');
            sys.body.innerHTML = '';
            sys.card.dataset.section = 'system';

            // CPU
            const cpuRow = document.createElement('div');
            cpuRow.style.marginBottom = '12px';
            cpuRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>CPU</span><span id="sys-cpu-val">' + Number(data.cpu_percent) + '%</span></div>';
            const cpuBar = createProgressBar(data.cpu_percent, true);
            cpuBar.querySelector('.progress-fill').id = 'sys-cpu-fill';
            cpuRow.appendChild(cpuBar);
            sys.body.appendChild(cpuRow);

            // RAM
            const ramRow = document.createElement('div');
            ramRow.style.marginBottom = '12px';
            ramRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>RAM</span><span id="sys-ram-val">' + Number(data.ram_used_gb) + ' / ' + Number(data.ram_total_gb) + ' ГБ</span></div>';
            const ramBar = createProgressBar(data.ram_percent, true);
            ramBar.querySelector('.progress-fill').id = 'sys-ram-fill';
            ramRow.appendChild(ramBar);
            sys.body.appendChild(ramRow);

            // Disk
            const diskRow = document.createElement('div');
            diskRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>Диск</span><span id="sys-disk-val">' + Number(data.disk_percent) + '%</span></div>';
            const diskBar = createProgressBar(data.disk_percent, true);
            diskBar.querySelector('.progress-fill').id = 'sys-disk-fill';
            diskRow.appendChild(diskBar);
            sys.body.appendChild(diskRow);

            // Providers
            prov.body.innerHTML = '';
            if (data.providers && data.providers.length) {
                const list = document.createElement('div');
                data.providers.forEach(function(p) {
                    const item = document.createElement('div');
                    item.className = 'provider-item';
                    item.innerHTML = '<span class="status-dot ' + (p.available ? 'active' : 'inactive') + '"></span><span>' + _escHtml(p.name) + '</span>';
                    list.appendChild(item);
                });
                prov.body.appendChild(list);
            } else {
                showEmpty(prov.body, 'Нет провайдеров');
            }

            // Info
            if (data.tools_count) {
                const info = createCard('ℹ️ Информация');
                info.body.innerHTML = '<div class="item-list"><div style="padding:6px 0">🛠 Инструментов: ' + Number(data.tools_count) + '</div></div>';
                grid.appendChild(info.card);
            }
        } catch(e) {
            showError(sys.body, e.message);
            showError(prov.body, e.message);
        }
    }

    async function renderNotes(container) {
        container.innerHTML = '<h2 class="section-title">📝 Заметки</h2>';

        // Notes grid
        const notesGrid = document.createElement('div');
        notesGrid.className = 'notes-grid';
        notesGrid.id = 'notes-grid';
        container.appendChild(notesGrid);

        // Reminders card below notes
        const remSection = document.createElement('div');
        remSection.className = 'cards-grid';
        remSection.style.marginTop = '24px';
        const remCard = createCard('⏰ Напоминания');
        const addRemBtn = document.createElement('button');
        addRemBtn.className = 'crud-add-btn';
        addRemBtn.textContent = '+';
        addRemBtn.title = 'Добавить напоминание';
        remCard.header.appendChild(addRemBtn);
        showLoading(remCard.body);
        remSection.appendChild(remCard.card);
        container.appendChild(remSection);

        // Archive toggle button
        const archiveToggle = document.createElement('button');
        archiveToggle.className = 'notes-archive-toggle';
        archiveToggle.innerHTML = '🗂 Архив';
        container.appendChild(archiveToggle);

        // Archive section (hidden by default)
        const archiveSection = document.createElement('div');
        archiveSection.className = 'notes-archive-section hidden';
        archiveSection.innerHTML = '<h3 class="notes-archive-title">🗂 Архив</h3>';
        const archiveGrid = document.createElement('div');
        archiveGrid.className = 'notes-grid';
        archiveSection.appendChild(archiveGrid);
        container.appendChild(archiveSection);

        archiveToggle.addEventListener('click', function() {
            const isHidden = archiveSection.classList.toggle('hidden');
            archiveToggle.classList.toggle('active', !isHidden);
            if (!isHidden) reloadArchive();
        });

        // FAB button
        const fab = document.createElement('button');
        fab.className = 'notes-fab';
        fab.textContent = '+';
        fab.title = 'Новая заметка';
        container.appendChild(fab);
        fab.addEventListener('click', function() {
            openNoteModal(null);
        });

        // ── Note modal ──

        var _saveTimer = null;
        var _currentNote = null;

        function openNoteModal(note) {
            _currentNote = note;

            // Overlay
            var overlay = document.createElement('div');
            overlay.className = 'note-modal-overlay';
            overlay.id = 'note-modal-overlay';

            var modal = document.createElement('div');
            modal.className = 'note-modal';

            // Title input
            var titleInput = document.createElement('input');
            titleInput.className = 'note-modal-title';
            titleInput.placeholder = 'Заголовок заметки';
            titleInput.value = note ? note.title : '';

            // Status indicator
            var status = document.createElement('div');
            status.className = 'note-modal-status';
            status.textContent = note ? 'Сохранено' : '';

            // Textarea
            var textarea = document.createElement('textarea');
            textarea.className = 'note-modal-textarea';
            textarea.placeholder = 'Начните писать...';
            textarea.value = note ? (note.content || '') : '';

            // Autosave with debounce
            function scheduleSave() {
                if (!_currentNote) return;
                status.textContent = 'Сохраняется...';
                status.className = 'note-modal-status saving';
                clearTimeout(_saveTimer);
                _saveTimer = setTimeout(async function() {
                    try {
                        await NexusAPI.put('/api/notes/' + _currentNote.id, {
                            title: titleInput.value.trim() || 'Без названия',
                            content: textarea.value
                        });
                        status.textContent = 'Сохранено';
                        status.className = 'note-modal-status saved';
                    } catch(e) {
                        status.textContent = 'Ошибка сохранения';
                        status.className = 'note-modal-status error';
                    }
                }, 2000);
            }

            textarea.addEventListener('input', scheduleSave);
            titleInput.addEventListener('input', scheduleSave);

            // Actions bar
            var actions = document.createElement('div');
            actions.className = 'note-modal-actions';

            var deleteBtn = document.createElement('button');
            deleteBtn.className = 'note-modal-btn danger';
            deleteBtn.innerHTML = '🗑 Удалить';

            var discussBtn = document.createElement('button');
            discussBtn.className = 'note-modal-btn';
            discussBtn.innerHTML = '💬 Обсудить с Нексусом';

            var archiveBtn = document.createElement('button');
            archiveBtn.className = 'note-modal-btn';
            archiveBtn.innerHTML = '📦 В архив';

            if (note) {
                deleteBtn.addEventListener('click', async function() {
                    if (!confirm('Удалить заметку «' + (note.title || 'Без названия') + '»?')) return;
                    try {
                        await NexusAPI.httpDelete('/api/notes/' + note.id);
                        closeModal();
                        reloadNotes();
                        reloadArchive();
                    } catch(e) { console.error(e); }
                });

                discussBtn.addEventListener('click', function() {
                    var text = 'Обсудим мою заметку:\n\n**' + (titleInput.value || note.title) + '**\n\n' + textarea.value;
                    closeModal();
                    NexusApp.navigate('chat');
                    setTimeout(function() { NexusChat.sendQuickAction(text); }, 100);
                });

                archiveBtn.addEventListener('click', async function() {
                    try {
                        await NexusAPI.post('/api/notes/' + note.id + '/archive');
                        closeModal();
                        reloadNotes();
                        reloadArchive();
                    } catch(e) { console.error(e); }
                });

                if (note.is_done) {
                    archiveBtn.innerHTML = '📦 Из архива';
                }
            }

            actions.appendChild(deleteBtn);
            actions.appendChild(discussBtn);
            actions.appendChild(archiveBtn);

            // Header row with status
            var headerRow = document.createElement('div');
            headerRow.className = 'note-modal-header';
            headerRow.appendChild(titleInput);
            headerRow.appendChild(status);

            modal.appendChild(headerRow);
            modal.appendChild(textarea);
            if (note) {
                modal.appendChild(actions);
            } else {
                // For new notes — show a create button
                var createActions = document.createElement('div');
                createActions.className = 'note-modal-actions';
                var createBtn = document.createElement('button');
                createBtn.className = 'note-modal-btn primary';
                createBtn.textContent = 'Создать';
                createBtn.addEventListener('click', async function() {
                    var t = titleInput.value.trim();
                    if (!t) { titleInput.focus(); return; }
                    try {
                        await NexusAPI.post('/api/notes', { title: t, content: textarea.value });
                        closeModal();
                        reloadNotes();
                    } catch(e) { console.error(e); }
                });
                var cancelBtn = document.createElement('button');
                cancelBtn.className = 'note-modal-btn';
                cancelBtn.textContent = 'Отмена';
                cancelBtn.addEventListener('click', closeModal);
                createActions.appendChild(cancelBtn);
                createActions.appendChild(createBtn);
                modal.appendChild(createActions);
            }

            overlay.appendChild(modal);
            document.body.appendChild(overlay);

            // Attach copilot to textarea
            if (window.NexusCopilot) {
                NexusCopilot.attach(textarea, 'note');
            }

            // Focus
            if (note) {
                textarea.focus();
            } else {
                titleInput.focus();
            }

            // Close on overlay click
            overlay.addEventListener('click', function(e) {
                if (e.target === overlay) closeModal();
            });

            // Close on Escape (skip if copilot is active)
            function onKey(e) {
                if (e.key === 'Escape') {
                    var activeGhost = modal.querySelector('.copilot-ghost-overlay.active');
                    var activePopup = modal.querySelector('.copilot-popup');
                    if (activeGhost || activePopup) return;
                    closeModal();
                }
            }
            document.addEventListener('keydown', onKey);
            overlay._onKey = onKey;
        }

        function closeModal() {
            clearTimeout(_saveTimer);
            var overlay = document.getElementById('note-modal-overlay');
            if (overlay) {
                if (overlay._onKey) document.removeEventListener('keydown', overlay._onKey);
                overlay.classList.add('closing');
                setTimeout(function() { overlay.remove(); }, 150);
            }
            _currentNote = null;
        }

        // ── Render note cards ──

        function renderNoteCard(note, targetGrid) {
            var card = document.createElement('div');
            card.className = 'note-card';

            var title = document.createElement('div');
            title.className = 'note-card-title';
            title.textContent = note.title || 'Без названия';

            var preview = document.createElement('div');
            preview.className = 'note-card-preview';
            preview.textContent = note.content ? note.content.substring(0, 200) : '';

            var date = document.createElement('div');
            date.className = 'note-card-date';
            date.textContent = timeAgo(note.updated_at || note.created_at);

            card.appendChild(title);
            if (note.content) card.appendChild(preview);
            card.appendChild(date);

            card.addEventListener('click', function() {
                openNoteModal(note);
            });

            targetGrid.appendChild(card);
        }

        async function reloadNotes() {
            notesGrid.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
            try {
                var data = await NexusAPI.get('/api/notes?archived=0');
                var notes = data.notes || [];
                notesGrid.innerHTML = '';

                if (notes.length) {
                    notes.forEach(function(n) { renderNoteCard(n, notesGrid); });
                } else {
                    notesGrid.innerHTML = '<div class="notes-empty">Нет заметок. Нажмите + чтобы создать.</div>';
                }
            } catch(e) {
                notesGrid.innerHTML = '<div class="error-msg">' + (e.message || 'Ошибка загрузки') + '</div>';
            }
        }

        async function reloadArchive() {
            archiveGrid.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
            try {
                var data = await NexusAPI.get('/api/notes?archived=1');
                var notes = data.notes || [];
                archiveGrid.innerHTML = '';

                if (notes.length) {
                    notes.forEach(function(n) { renderNoteCard(n, archiveGrid); });
                } else {
                    archiveGrid.innerHTML = '<div class="notes-empty">Архив пуст</div>';
                }
            } catch(e) {
                archiveGrid.innerHTML = '<div class="error-msg">' + (e.message || 'Ошибка') + '</div>';
            }
        }

        async function reloadReminders() {
            showLoading(remCard.body);
            try {
                const data = await NexusAPI.get('/api/reminders');
                const reminders = (data.reminders || []).filter(function(r) { return !r.is_done; });

                remCard.body.innerHTML = '';

                // Inline create form
                const createForm = document.createElement('div');
                createForm.className = 'crud-form hidden';
                createForm.innerHTML = '<input class="crud-input" placeholder="Текст напоминания" />' +
                    '<input class="crud-input" type="datetime-local" />' +
                    '<input class="crud-input" placeholder="Повтор (cron), напр. 0 9 * * *" />' +
                    '<div class="crud-form-actions">' +
                    '<button class="crud-btn-submit">Добавить</button>' +
                    '<button class="crud-btn-cancel">Отмена</button>' +
                    '</div>';
                remCard.body.appendChild(createForm);

                addRemBtn.onclick = function() {
                    createForm.classList.toggle('hidden');
                    if (!createForm.classList.contains('hidden')) {
                        createForm.querySelector('.crud-input').focus();
                    }
                };

                createForm.querySelector('.crud-btn-submit').onclick = async function() {
                    const text = createForm.querySelectorAll('.crud-input')[0].value.trim();
                    const dtVal = createForm.querySelectorAll('.crud-input')[1].value;
                    const cron = createForm.querySelectorAll('.crud-input')[2].value.trim();
                    if (!text || !dtVal) return;
                    // Convert datetime-local value to ISO string
                    const remindAt = new Date(dtVal).toISOString().slice(0, 19);
                    const body = { text: text, remind_at: remindAt };
                    if (cron) body.cron = cron;
                    try {
                        await NexusAPI.post('/api/reminders', body);
                        createForm.classList.add('hidden');
                        createForm.querySelectorAll('.crud-input').forEach(function(i) { i.value = ''; });
                        reloadReminders();
                    } catch(e) { console.error(e); }
                };

                createForm.querySelector('.crud-btn-cancel').onclick = function() {
                    createForm.classList.add('hidden');
                };

                if (reminders.length) {
                    const list = document.createElement('ul');
                    list.className = 'item-list';
                    reminders.forEach(function(r) {
                        const li = document.createElement('li');
                        const info = document.createElement('span');
                        info.style.flex = '1';
                        let timeStr = r.remind_at || '';
                        try {
                            const d = new Date(r.remind_at);
                            timeStr = d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
                        } catch(_) {}
                        info.innerHTML = _escHtml(r.text) + ' <span class="text-muted" style="font-size:0.85em">' + _escHtml(timeStr) + '</span>';
                        if (r.repeat_cron) {
                            info.innerHTML += ' <span class="badge">↺</span>';
                        }
                        const delBtn = document.createElement('button');
                        delBtn.className = 'crud-del-btn';
                        delBtn.textContent = '×';
                        delBtn.addEventListener('click', async function() {
                            try {
                                await NexusAPI.httpDelete('/api/reminders/' + r.id);
                                reloadReminders();
                            } catch(e) { console.error(e); }
                        });
                        li.appendChild(info);
                        li.appendChild(delBtn);
                        list.appendChild(li);
                    });
                    remCard.body.appendChild(list);
                } else {
                    const empty = document.createElement('div');
                    empty.className = 'text-muted';
                    empty.style.padding = '12px 0';
                    empty.textContent = 'Нет активных напоминаний';
                    remCard.body.appendChild(empty);
                }
            } catch(e) {
                showError(remCard.body, e.message);
            }
        }

        reloadNotes();
        reloadReminders();
    }

    async function renderMemory(container) {
        container.innerHTML =
            '<div class="section-header-row">' +
                '<h2 class="section-title">🧠 Память</h2>' +
                '<button class="what-is-btn" id="memory-explain-btn">❓ Что это?</button>' +
            '</div>' +
            '<div class="cards-grid" id="memory-grid"></div>';
        const grid = container.querySelector('#memory-grid');
        var memoryExplainBtn = container.querySelector('#memory-explain-btn');
        memoryExplainBtn.addEventListener('click', function() {
            var prompt = 'Объясни мне систему памяти NEXUS: как работает SQLite + FTS5, что хранится в таблицах, как используется в контексте разговора, и что такое граф знаний.';
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });

        const searchCard = createCard('🔍 Поиск памяти');
        grid.appendChild(searchCard.card);

        const saveCard = createCard('💾 Запомнить');
        grid.appendChild(saveCard.card);

        // Search UI
        searchCard.body.innerHTML = '';
        const searchRow = document.createElement('div');
        searchRow.style.cssText = 'display:flex;gap:8px;margin-bottom:12px';
        const searchInput = document.createElement('input');
        searchInput.className = 'crud-input';
        searchInput.style.flex = '1';
        searchInput.placeholder = 'Поиск по памяти...';
        const searchBtn = document.createElement('button');
        searchBtn.className = 'crud-btn-submit';
        searchBtn.textContent = 'Найти';
        searchRow.appendChild(searchInput);
        searchRow.appendChild(searchBtn);
        const resultsDiv = document.createElement('div');
        resultsDiv.id = 'memory-results';
        searchCard.body.appendChild(searchRow);
        searchCard.body.appendChild(resultsDiv);

        async function doSearch() {
            const q = searchInput.value.trim();
            if (!q) return;
            resultsDiv.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
            try {
                const data = await NexusAPI.get('/api/memories?q=' + encodeURIComponent(q));
                const items = Array.isArray(data) ? data : (data.memories || []);
                if (!items.length) {
                    resultsDiv.innerHTML = '<div class="text-muted" style="padding:8px 0">Ничего не найдено</div>';
                    return;
                }
                const list = document.createElement('ul');
                list.className = 'item-list';
                items.forEach(function(m) {
                    const li = document.createElement('li');
                    li.style.cssText = 'flex-direction:column;align-items:flex-start;gap:4px';
                    const topRow = document.createElement('div');
                    topRow.style.cssText = 'display:flex;align-items:flex-start;width:100%;gap:8px';
                    const content = document.createElement('div');
                    content.style.flex = '1';
                    content.textContent = m.content || m.text || JSON.stringify(m);
                    const delBtn = document.createElement('button');
                    delBtn.className = 'crud-del-btn';
                    delBtn.textContent = '×';
                    delBtn.title = 'Удалить';
                    delBtn.addEventListener('click', async function() {
                        try {
                            await NexusAPI.httpDelete('/api/memories/' + m.id);
                            doSearch();
                        } catch(e) { console.error(e); }
                    });
                    topRow.appendChild(content);
                    topRow.appendChild(delBtn);
                    const meta = document.createElement('div');
                    meta.className = 'text-muted';
                    meta.style.fontSize = '0.82em';
                    if (m.category) meta.innerHTML = '<span class="badge">' + _escHtml(m.category) + '</span>';
                    if (m.created_at) meta.innerHTML += ' ' + timeAgo(m.created_at);
                    li.appendChild(topRow);
                    li.appendChild(meta);
                    list.appendChild(li);
                });
                resultsDiv.innerHTML = '';
                resultsDiv.appendChild(list);
            } catch(e) {
                resultsDiv.innerHTML = '<div class="error-msg">' + _escHtml(e.message) + '</div>';
            }
        }

        searchBtn.addEventListener('click', doSearch);
        searchInput.addEventListener('keydown', function(e) { if (e.key === 'Enter') doSearch(); });

        // Save memory UI
        saveCard.body.innerHTML = '';
        const textarea = document.createElement('textarea');
        textarea.className = 'crud-input';
        textarea.style.cssText = 'width:100%;min-height:80px;resize:vertical;margin-bottom:8px';
        textarea.placeholder = 'Что запомнить?';
        const saveBtn = document.createElement('button');
        saveBtn.className = 'crud-btn-submit';
        saveBtn.textContent = 'Запомнить';
        const saveMsg = document.createElement('div');
        saveMsg.style.cssText = 'margin-top:8px;font-size:0.85em';

        saveBtn.addEventListener('click', async function() {
            const text = textarea.value.trim();
            if (!text) return;
            saveBtn.disabled = true;
            saveMsg.textContent = '';
            try {
                await NexusAPI.post('/api/remember', { text: text });
                textarea.value = '';
                saveMsg.style.color = '#00e5c8';
                saveMsg.textContent = 'Запомнено!';
            } catch(e) {
                saveMsg.style.color = '#ff4466';
                saveMsg.textContent = 'Ошибка: ' + e.message;
            } finally {
                saveBtn.disabled = false;
                setTimeout(function() { saveMsg.textContent = ''; }, 3000);
            }
        });

        saveCard.body.appendChild(textarea);
        saveCard.body.appendChild(saveBtn);
        saveCard.body.appendChild(saveMsg);
    }

    async function renderFeeds(container) {
        container.innerHTML =
            '<div class="section-header-row">' +
                '<h2 class="section-title">📡 Контент-фиды</h2>' +
                '<button class="what-is-btn" id="feeds-explain-btn">❓ Что это?</button>' +
            '</div>' +
            '<div class="cards-grid" id="feeds-grid"></div>';
        const grid = container.querySelector('#feeds-grid');
        var _feedsLoadedData = null;
        var feedsExplainBtn = container.querySelector('#feeds-explain-btn');
        feedsExplainBtn.addEventListener('click', function() {
            var count = _feedsLoadedData ? Object.keys(_feedsLoadedData.feeds || {}).length : 0;
            var prompt = 'Объясни мне фиды контента в NEXUS: ' + count + ' источников, что это за контент и как им пользоваться.';
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });

        const controls = createCard('🎛 Управление фидами');
        showLoading(controls.body);
        grid.appendChild(controls.card);

        const recent = createCard('📰 Последний контент');
        recent.card.id = 'feeds-recent-card';
        showLoading(recent.body);
        grid.appendChild(recent.card);

        try {
            const [feedData, itemsData] = await Promise.all([
                NexusAPI.get('/api/feeds').then(function(d) { _feedsLoadedData = d; return d; }),
                NexusAPI.get('/api/feeds/items?limit=15'),
            ]);

            controls.body.innerHTML = '';
            const feeds = feedData.feeds || {};
            const feedNames = Object.keys(feeds);
            if (feedNames.length) {
                feedNames.forEach(function(name) {
                    const f = feeds[name];
                    const row = document.createElement('div');
                    row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:8px 0;border-bottom:1px solid rgba(255,255,255,0.05)';
                    const info = document.createElement('div');
                    info.style.flex = '1';
                    info.innerHTML = '<div>' + _escHtml(name) + '</div><div class="text-muted" style="font-size:0.85em">' + (f.items_count || 0) + ' items · ' + timeAgo(f.last_check) + '</div>';
                    const refreshBtn = document.createElement('button');
                    refreshBtn.className = 'feed-check-btn';
                    refreshBtn.title = 'Проверить сейчас';
                    refreshBtn.textContent = '⟳';
                    refreshBtn.style.cssText = 'background:none;border:none;color:#00e5c8;font-size:1.1em;cursor:pointer;padding:0 6px;opacity:0.7';
                    refreshBtn.addEventListener('click', function() {
                        refreshBtn.style.opacity = '0.3';
                        NexusAPI.post('/api/feeds/' + encodeURIComponent(name) + '/check').then(function() {
                            refreshBtn.style.opacity = '0.7';
                        }).catch(function() { refreshBtn.style.opacity = '0.7'; });
                    });
                    row.appendChild(info);
                    row.appendChild(refreshBtn);
                    row.appendChild(createToggle(f.enabled, function(checked) {
                        NexusAPI.post('/api/feeds/' + encodeURIComponent(name) + '/toggle', { enabled: checked }).catch(function(err) {
                            console.error(err);
                            NexusApp.showToast('Не удалось изменить статус фида');
                        });
                    }));
                    controls.body.appendChild(row);
                });
            } else {
                showEmpty(controls.body, 'Нет фидов');
            }

            recent.body.innerHTML = '';
            const items = itemsData.items || [];
            if (items.length) {
                const list = document.createElement('ul');
                list.className = 'item-list';
                items.forEach(function(item) {
                    const li = document.createElement('li');
                    li.style.flexDirection = 'column';
                    li.style.alignItems = 'flex-start';
                    let html = '<div>';
                    if (item.url && /^https?:\/\//.test(item.url)) {
                        html += '<a href="' + _escHtml(item.url) + '" target="_blank" rel="noopener noreferrer">' + _escHtml(item.title) + '</a>';
                    } else {
                        html += _escHtml(item.title);
                    }
                    html += '</div>';
                    html += '<div class="text-muted" style="font-size:0.85em"><span class="badge">' + _escHtml(item.feed_name) + '</span> · ' + timeAgo(item.created_at) + '</div>';
                    li.innerHTML = html;
                    list.appendChild(li);
                });
                recent.body.appendChild(list);
            } else {
                showEmpty(recent.body, 'Нет контента');
            }
        } catch(e) {
            showError(controls.body, e.message);
            showError(recent.body, e.message);
        }
    }

    async function renderSymbiont(container) {
        container.innerHTML =
            '<div class="section-header-row">' +
                '<h2 class="section-title">🤖 Симбионт</h2>' +
                '<button class="what-is-btn" id="symbiont-explain-btn">❓ Что это?</button>' +
            '</div>' +
            '<div class="cards-grid" id="symbiont-grid"></div>';
        const grid = container.querySelector('#symbiont-grid');
        const explainBtn = container.querySelector('#symbiont-explain-btn');

        var _loadedData = null;
        explainBtn.addEventListener('click', function() {
            var prompt = _buildSymbiontPrompt(_loadedData);
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });

        const mon = createCard('📡 Мониторы');
        _addCardDesc(mon.header, 'Фоновые агенты — следят за системой, крипто и новостями в реальном времени');
        showLoading(mon.body);
        grid.appendChild(mon.card);

        const alertsCard = createCard('⚠️ Алерты');
        _addCardDesc(alertsCard.header, 'Срабатывают когда монитор замечает что-то важное');
        showLoading(alertsCard.body);
        grid.appendChild(alertsCard.card);

        const habitsCard = createCard('🧩 Привычки');
        _addCardDesc(habitsCard.header, 'Паттерны твоего поведения, выученные Нексусом автоматически');
        showLoading(habitsCard.body);
        grid.appendChild(habitsCard.card);

        const moodCard = createCard('😊 Настроение');
        _addCardDesc(moodCard.header, 'Личный трекер эмоций — используется в утреннем брифинге');
        showLoading(moodCard.body);
        grid.appendChild(moodCard.card);

        try {
            const [monData, alertsData, habitsData, moodData] = await Promise.all([
                NexusAPI.get('/api/monitors'),
                NexusAPI.get('/api/alerts?limit=10'),
                NexusAPI.get('/api/habits'),
                NexusAPI.get('/api/mood?days=30'),
            ]);
            _loadedData = { monData, alertsData, habitsData, moodData };

            const monitors = monData.monitors || [];
            const alertList = alertsData.alerts || [];
            const patternList = habitsData.habits || [];
            const moodEntries = moodData.entries || [];
            const isEmpty = alertList.length === 0 && patternList.length === 0 && moodEntries.length === 0;

            // ── Monitors ──────────────────────────────────────────────────────
            mon.body.innerHTML = '';
            var MONITOR_META = {
                system: { icon: '💻', label: 'Системный монитор',   desc: 'CPU, RAM, диск — алертит при высокой нагрузке' },
                crypto: { icon: '₿',  label: 'Крипто монитор',     desc: 'Цены BTC/ETH — алертит при резких изменениях' },
                news:   { icon: '📰', label: 'Новостной монитор',   desc: 'Важные события из RSS-источников' },
            };
            if (monitors.length) {
                monitors.forEach(function(m) {
                    var meta = MONITOR_META[m.name] || { icon: '📡', label: m.name, desc: '' };
                    var item = document.createElement('div');
                    item.className = 'monitor-item';

                    var dot = document.createElement('span');
                    dot.className = 'status-dot ' + (m.enabled ? 'active' : 'inactive');

                    var iconSpan = document.createElement('span');
                    iconSpan.className = 'monitor-icon';
                    iconSpan.textContent = meta.icon;

                    var infoDiv = document.createElement('div');
                    infoDiv.className = 'monitor-info';
                    var labelSpan = document.createElement('span');
                    labelSpan.className = 'monitor-label';
                    labelSpan.textContent = meta.label;
                    infoDiv.appendChild(labelSpan);
                    if (meta.desc) {
                        var descSpan = document.createElement('span');
                        descSpan.className = 'monitor-desc text-muted';
                        descSpan.textContent = meta.desc;
                        infoDiv.appendChild(descSpan);
                    }

                    var intervalSpan = document.createElement('span');
                    intervalSpan.className = 'monitor-interval text-muted';
                    intervalSpan.textContent = 'каждые ' + (m.interval || '?') + ' мин';

                    item.appendChild(dot);
                    item.appendChild(iconSpan);
                    item.appendChild(infoDiv);
                    item.appendChild(intervalSpan);
                    item.appendChild(createToggle(m.enabled, function(checked) {
                        dot.className = 'status-dot ' + (checked ? 'active' : 'inactive');
                        NexusAPI.post('/api/monitors/' + encodeURIComponent(m.name) + '/toggle', { enabled: checked }).catch(function(err) {
                            console.error(err);
                            dot.className = 'status-dot ' + (checked ? 'inactive' : 'active'); // revert optimistic update
                            NexusApp.showToast('Не удалось изменить статус монитора');
                        });
                    }));
                    mon.body.appendChild(item);
                });
            } else {
                mon.body.innerHTML = '<div class="symbiont-onboarding">' +
                    '<div class="onboard-title">Мониторы не найдены</div>' +
                    '<div class="onboard-hint">Мониторы запускаются автоматически при старте NEXUS. Перезапусти сервер.</div>' +
                    '</div>';
            }

            // ── Alerts ────────────────────────────────────────────────────────
            alertsCard.body.innerHTML = '';
            if (alertList.length) {
                var list = document.createElement('ul');
                list.className = 'item-list';
                alertList.forEach(function(a) {
                    var li = document.createElement('li');
                    li.style.cssText = 'flex-direction:column;align-items:flex-start';
                    var topRow = document.createElement('div');
                    topRow.style.cssText = 'display:flex;align-items:center;width:100%;gap:8px';
                    var info = document.createElement('div');
                    info.style.flex = '1';
                    info.innerHTML = '<div>' + _escHtml(a.alert_key || a.monitor_type) + '</div>' +
                        '<div class="text-muted" style="font-size:0.85em">' + _escHtml(a.monitor_type) + ' · ' + timeAgo(a.created_at) + '</div>';
                    var delBtn = document.createElement('button');
                    delBtn.className = 'crud-del-btn';
                    delBtn.textContent = '×';
                    delBtn.title = 'Скрыть';
                    delBtn.addEventListener('click', async function() {
                        try {
                            await NexusAPI.httpDelete('/api/alerts/' + a.id);
                            renderSymbiont(container);
                        } catch(e) { console.error(e); }
                    });
                    topRow.appendChild(info);
                    topRow.appendChild(delBtn);
                    li.appendChild(topRow);
                    list.appendChild(li);
                });
                alertsCard.body.appendChild(list);
            } else {
                alertsCard.body.innerHTML =
                    '<div class="all-clear-state">' +
                        '<span class="all-clear-icon">✅</span>' +
                        '<div class="all-clear-text">' +
                            '<div>Всё спокойно</div>' +
                            '<div class="text-muted" style="font-size:0.85em">Алерты появятся, когда монитор что-то обнаружит</div>' +
                        '</div>' +
                    '</div>';
            }

            // ── Habits ────────────────────────────────────────────────────────
            habitsCard.body.innerHTML = '';
            if (patternList.length) {
                var hList = document.createElement('ul');
                hList.className = 'item-list';
                patternList.forEach(function(p) {
                    var confPct = Math.round((p.confidence || 0) * 100);
                    var li = document.createElement('li');
                    li.innerHTML =
                        '<div style="flex:1">' +
                            '<div>' + _escHtml(p.pattern_type) + ': <strong>' + _escHtml(p.pattern_key) + '</strong></div>' +
                            '<div class="text-muted" style="font-size:0.85em">' + p.frequency + '× · уверенность ' + confPct + '%</div>' +
                        '</div>';
                    hList.appendChild(li);
                });
                habitsCard.body.appendChild(hList);
            } else {
                habitsCard.body.innerHTML =
                    '<div class="symbiont-onboarding">' +
                        '<div class="onboard-title">Привычки ещё не определены</div>' +
                        '<div class="onboard-hint">Нексус учится на каждом твоём сообщении. После ~20 взаимодействий здесь появятся паттерны: любимое время общения, частые темы, стиль запросов.</div>' +
                    '</div>';
            }

            // ── Mood ──────────────────────────────────────────────────────────
            moodCard.body.innerHTML = '';
            var MOOD_EMOJI  = ['', '😞', '😐', '🙂', '😊', '🤩'];
            var MOOD_LABELS = ['', 'Плохо', 'Так себе', 'Нормально', 'Хорошо', 'Отлично'];

            var moodInputRow = document.createElement('div');
            moodInputRow.className = 'mood-input-row';
            var moodLabel = document.createElement('div');
            moodLabel.className = 'text-muted mood-input-label';
            moodLabel.textContent = 'Как ты сейчас?';
            moodInputRow.appendChild(moodLabel);
            var moodBtns = document.createElement('div');
            moodBtns.className = 'mood-buttons';
            [1,2,3,4,5].forEach(function(score) {
                var btn = document.createElement('button');
                btn.className = 'mood-btn';
                btn.textContent = MOOD_EMOJI[score];
                btn.title = MOOD_LABELS[score] + ' (' + score + '/5)';
                btn.addEventListener('click', function() {
                    NexusAPI.post('/api/mood', { score: score, note: '' }).then(function() {
                        renderSymbiont(container);
                    }).catch(function(err) {
                        console.error(err);
                        NexusApp.showToast('Не удалось сохранить настроение');
                    });
                });
                moodBtns.appendChild(btn);
            });
            moodInputRow.appendChild(moodBtns);
            moodCard.body.appendChild(moodInputRow);

            if (moodEntries.length === 0) {
                var moodOnboard = document.createElement('div');
                moodOnboard.className = 'symbiont-onboarding';
                moodOnboard.innerHTML =
                    '<div class="onboard-hint">Нажми эмодзи выше — первая запись появится здесь. Нексус учитывает настроение в утреннем брифинге.</div>';
                moodCard.body.appendChild(moodOnboard);
            } else {
                var moodHistory = document.createElement('div');
                moodHistory.className = 'mood-history';
                moodEntries.slice(0, 7).forEach(function(entry) {
                    var row = document.createElement('div');
                    row.className = 'mood-entry';
                    row.innerHTML =
                        '<span class="mood-entry-emoji">' + (MOOD_EMOJI[entry.score] || '?') + '</span>' +
                        '<span class="mood-entry-label">' + (MOOD_LABELS[entry.score] || '') + '</span>' +
                        '<span class="text-muted mood-entry-time">' + timeAgo(entry.created_at) + '</span>';
                    if (entry.note) {
                        row.innerHTML += '<span class="text-muted mood-entry-note"> — ' + _escHtml(entry.note) + '</span>';
                    }
                    moodHistory.appendChild(row);
                });
                moodCard.body.appendChild(moodHistory);
            }

            // ── Global onboarding banner (new user / fresh install) ────────────
            if (isEmpty) {
                var banner = document.createElement('div');
                banner.className = 'symbiont-welcome-banner';
                banner.innerHTML =
                    '<div class="symbiont-welcome-icon">🤖</div>' +
                    '<div class="symbiont-welcome-content">' +
                        '<div class="symbiont-welcome-title">Добро пожаловать в Симбионт</div>' +
                        '<div class="symbiont-welcome-steps">' +
                            '<div class="onboard-step"><span class="step-num">1</span>Включи мониторы ниже — они начнут следить за системой и присылать алерты</div>' +
                            '<div class="onboard-step"><span class="step-num">2</span>Пообщайся с Нексусом — привычки появятся автоматически после ~20 сообщений</div>' +
                            '<div class="onboard-step"><span class="step-num">3</span>Отметь настроение кнопками ниже — Нексус учтёт его в следующем брифинге</div>' +
                        '</div>' +
                    '</div>' +
                    '<button class="what-is-btn" id="symbiont-banner-explain-btn">❓ Объясни подробнее</button>';
                grid.insertBefore(banner, grid.firstChild);
                container.querySelector('#symbiont-banner-explain-btn').addEventListener('click', function() {
                    var prompt = _buildSymbiontPrompt(_loadedData);
                    NexusApp.navigate('chat');
                    setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
                });
            }

        } catch(e) {
            showError(mon.body, e.message);
            showError(alertsCard.body, e.message);
            showError(habitsCard.body, e.message);
            showError(moodCard.body, e.message);
        }
    }

    function _addCardDesc(header, text) {
        var h3 = header.querySelector('h3');
        var group = document.createElement('div');
        group.className = 'card-title-group';
        header.insertBefore(group, h3);
        group.appendChild(h3);
        var desc = document.createElement('div');
        desc.className = 'card-desc text-muted';
        desc.textContent = text;
        group.appendChild(desc);
    }

    function _buildSymbiontPrompt(data) {
        if (!data) {
            return 'Объясни мне вкладку "Симбионт" в NEXUS: что такое мониторы, алерты, привычки и трекер настроения, как этим пользоваться.';
        }
        var monitors = data.monData.monitors || [];
        var enabled  = monitors.filter(function(m) { return m.enabled; }).map(function(m) { return m.name; });
        var disabled = monitors.filter(function(m) { return !m.enabled; }).map(function(m) { return m.name; });
        var alertCount = (data.alertsData.alerts || []).length;
        var habitCount = (data.habitsData.habits || []).length;
        var moodCount  = (data.moodData.entries || []).length;
        return 'Объясни мне вкладку "Симбионт" в NEXUS на основе моих текущих данных:\n' +
            '- Мониторы: ' + monitors.length + ' всего, включены: [' + (enabled.join(', ') || 'нет') + '], выключены: [' + (disabled.join(', ') || 'нет') + ']\n' +
            '- Алертов в истории: ' + alertCount + '\n' +
            '- Обнаружено привычек: ' + habitCount + '\n' +
            '- Записей настроения (30 дней): ' + moodCount + '\n' +
            'Объясни что делает каждый раздел, что означают мои текущие данные, и что стоит настроить в первую очередь.';
    }

    function _escHtml(str) {
        if (!str) return '';
        return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    async function renderApps(container) {
        container.innerHTML = '<h2 class="section-title">📦 Приложения</h2><div id="apps-content" style="padding:0 20px 20px"></div>';
        const content = container.querySelector('#apps-content');
        content.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';

        try {
            const data = await NexusAPI.get('/api/apps');
            const categories = data.categories || {};
            const catKeys = Object.keys(categories);
            content.innerHTML = '';

            if (!catKeys.length) {
                content.innerHTML = '<div class="text-muted">Нет приложений</div>';
                return;
            }

            const CAT_LABELS = {
                browser: '🌐 Браузеры', editor: '📝 Редакторы', terminal: '💻 Терминалы',
                media: '🎵 Медиа', chat: '💬 Мессенджеры', game: '🎮 Игры',
                dev: '🔧 Разработка', utility: '🛠 Утилиты', other: '📁 Прочее',
            };

            catKeys.sort().forEach(function(cat) {
                const apps = categories[cat];
                if (!apps || !apps.length) return;

                const section = document.createElement('div');
                section.style.marginBottom = '16px';

                const header = document.createElement('div');
                header.style.cssText = 'font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#00e5c8;margin-bottom:10px;cursor:pointer;user-select:none';
                header.textContent = CAT_LABELS[cat] || cat;

                const list = document.createElement('div');
                list.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px';

                apps.forEach(function(app) {
                    const item = document.createElement('div');
                    item.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:8px 12px;background:#0c0c14;border:1px solid rgba(255,255,255,0.06);border-radius:10px;gap:8px';
                    const nameSpan = document.createElement('span');
                    nameSpan.style.cssText = 'flex:1;font-size:0.88rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
                    nameSpan.textContent = app.name;
                    if (!app.installed) nameSpan.style.color = '#555';

                    const launchBtn = document.createElement('button');
                    launchBtn.className = 'crud-btn-submit';
                    launchBtn.style.padding = '4px 10px';
                    launchBtn.style.fontSize = '0.78rem';
                    launchBtn.style.whiteSpace = 'nowrap';
                    launchBtn.textContent = '▶';
                    launchBtn.title = 'Запустить ' + app.name;
                    launchBtn.disabled = !app.installed;

                    launchBtn.addEventListener('click', async function() {
                        launchBtn.disabled = true;
                        launchBtn.textContent = '…';
                        try {
                            await NexusAPI.post('/api/apps/' + encodeURIComponent(app.id) + '/launch');
                            launchBtn.textContent = '✓';
                            setTimeout(function() { launchBtn.textContent = '▶'; launchBtn.disabled = false; }, 2000);
                        } catch(e) {
                            launchBtn.textContent = '!';
                            setTimeout(function() { launchBtn.textContent = '▶'; launchBtn.disabled = false; }, 2000);
                        }
                    });

                    item.appendChild(nameSpan);
                    item.appendChild(launchBtn);
                    list.appendChild(item);
                });

                header.addEventListener('click', function() {
                    list.style.display = list.style.display === 'none' ? 'grid' : 'none';
                });

                section.appendChild(header);
                section.appendChild(list);
                content.appendChild(section);
            });
        } catch(e) {
            content.innerHTML = '<div class="error-msg">' + _escHtml(e.message) + '</div>';
        }
    }

    async function renderTools(container) {
        container.innerHTML =
            '<div class="section-header-row" style="padding:0 20px">' +
                '<h2 class="section-title">🛠 Инструменты</h2>' +
                '<button class="what-is-btn" id="tools-explain-btn">❓ Что это?</button>' +
            '</div>' +
            '<div id="tools-content" style="padding:0 20px 20px"></div>';
        var content = container.querySelector('#tools-content');
        var toolsExplainBtn = container.querySelector('#tools-explain-btn');
        var _toolsData = null;
        toolsExplainBtn.addEventListener('click', function() {
            var toolCount = 0, groupCount = 0;
            if (_toolsData) {
                toolCount = (_toolsData.core || []).length + (_toolsData.groups || []).reduce(function(acc, g) { return acc + (g.tools || []).length; }, 0);
                groupCount = (_toolsData.groups || []).length;
            }
            var prompt = toolCount
                ? 'Объясни мне систему инструментов NEXUS: ' + toolCount + ' инструментов в ' + groupCount + ' группах. Какие есть и для чего.'
                : 'Объясни мне систему инструментов NEXUS: какие группы инструментов есть, для чего они нужны и как их включать.';
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });
        content.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';

        try {
            var data = await NexusAPI.get('/api/tools');
            _toolsData = data;
            content.innerHTML = '';

            // Core tools section (always-on)
            var coreTools = data.core || [];
            if (coreTools.length) {
                var coreSection = document.createElement('div');
                coreSection.style.marginBottom = '24px';

                var coreHeader = document.createElement('div');
                coreHeader.style.cssText = 'display:flex;align-items:center;gap:8px;margin-bottom:12px';
                coreHeader.innerHTML = '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#00e5c8">Базовые инструменты</span>' +
                    '<span class="badge" style="background:rgba(0,229,200,0.1);color:#00e5c8">всегда активны</span>';
                coreSection.appendChild(coreHeader);

                var coreGrid = document.createElement('div');
                coreGrid.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px';
                coreTools.forEach(function(tool) {
                    var item = document.createElement('div');
                    item.style.cssText = 'padding:8px 12px;background:#0c0c14;border:1px solid rgba(255,255,255,0.06);border-radius:10px';
                    item.innerHTML = '<div style="font-size:0.88rem;margin-bottom:2px">' + _escHtml(tool.name) + '</div>' +
                        '<div style="font-size:0.75rem;color:#555;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + _escHtml(tool.description) + '</div>';
                    coreGrid.appendChild(item);
                });
                coreSection.appendChild(coreGrid);
                content.appendChild(coreSection);
            }

            // Tool groups with toggles
            var groups = data.groups || [];
            groups.forEach(function(group) {
                var section = document.createElement('div');
                section.style.marginBottom = '20px';

                var header = document.createElement('div');
                header.style.cssText = 'display:flex;align-items:center;justify-content:space-between;margin-bottom:10px';

                var left = document.createElement('div');
                left.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none';
                left.innerHTML = '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#00e5c8">' + _escHtml(group.name) + '</span>' +
                    '<span style="font-size:0.75rem;color:#555">' + _escHtml(group.description) + '</span>';

                var toggle = createToggle(group.enabled, function(enabled) {
                    NexusAPI.post('/api/tools/groups/' + encodeURIComponent(group.name) + '/toggle', { enabled: enabled }).catch(function(e) {
                        console.error('Toggle failed:', e);
                    });
                    toolsList.style.opacity = enabled ? '1' : '0.4';
                });

                header.appendChild(left);
                header.appendChild(toggle);
                section.appendChild(header);

                var toolsList = document.createElement('div');
                toolsList.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;transition:opacity 0.2s';
                if (!group.enabled) toolsList.style.opacity = '0.4';

                (group.tools || []).forEach(function(tool) {
                    var item = document.createElement('div');
                    item.style.cssText = 'padding:8px 12px;background:#0c0c14;border:1px solid rgba(255,255,255,0.06);border-radius:10px';
                    item.innerHTML = '<div style="font-size:0.88rem;margin-bottom:2px">' + _escHtml(tool.name) + '</div>' +
                        '<div style="font-size:0.75rem;color:#555;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + _escHtml(tool.description) + '</div>';
                    toolsList.appendChild(item);
                });

                left.addEventListener('click', function() {
                    toolsList.style.display = toolsList.style.display === 'none' ? 'grid' : 'none';
                });

                section.appendChild(toolsList);
                content.appendChild(section);
            });

            // MCP servers section
            try {
                var mcpData = await NexusAPI.get('/api/mcp/servers');
                var mcpServers = mcpData.servers || [];
                if (mcpServers.length) {
                    var mcpHeader = document.createElement('div');
                    mcpHeader.style.cssText = 'display:flex;align-items:center;gap:8px;margin:24px 0 12px';
                    mcpHeader.innerHTML = '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#a78bfa">MCP Серверы</span>' +
                        '<span class="badge" style="background:rgba(167,139,250,0.1);color:#a78bfa">внешние</span>';
                    content.appendChild(mcpHeader);

                    mcpServers.forEach(function(server) {
                        var section = document.createElement('div');
                        section.style.marginBottom = '20px';

                        var header = document.createElement('div');
                        header.style.cssText = 'display:flex;align-items:center;justify-content:space-between;margin-bottom:10px';

                        var left = document.createElement('div');
                        left.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none';
                        var statusDot = server.connected ? '<span style="width:6px;height:6px;border-radius:50%;background:#00e676;display:inline-block"></span>' :
                            '<span style="width:6px;height:6px;border-radius:50%;background:#ff5252;display:inline-block"></span>';
                        left.innerHTML = statusDot +
                            '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#a78bfa">' + _escHtml(server.name) + '</span>' +
                            '<span class="badge" style="background:rgba(255,255,255,0.05);color:#777;font-size:0.65rem">' + _escHtml(server.transport) + '</span>' +
                            '<span style="font-size:0.75rem;color:#555">' + Number(server.tools_count) + ' tools</span>';

                        var controls = document.createElement('div');
                        controls.style.cssText = 'display:flex;align-items:center;gap:8px';

                        var reloadBtn = document.createElement('button');
                        reloadBtn.textContent = '↻';
                        reloadBtn.title = 'Переподключить';
                        reloadBtn.style.cssText = 'background:none;border:1px solid rgba(255,255,255,0.1);color:#aaa;border-radius:6px;padding:2px 8px;cursor:pointer;font-size:0.8rem';
                        reloadBtn.addEventListener('click', function(e) {
                            e.stopPropagation();
                            reloadBtn.disabled = true;
                            NexusAPI.post('/api/mcp/servers/' + encodeURIComponent(server.name) + '/reload').then(function() {
                                renderTools(container);
                            }).catch(function(err) {
                                console.error('MCP reload failed:', err);
                                reloadBtn.disabled = false;
                            });
                        });

                        if (!server.connected) {
                            var logsBtn = document.createElement('button');
                            logsBtn.textContent = 'stderr';
                            logsBtn.title = 'Посмотреть stderr лог сервера';
                            logsBtn.style.cssText = 'background:none;border:1px solid rgba(255,82,82,0.3);color:#ff5252;border-radius:6px;padding:2px 8px;cursor:pointer;font-size:0.72rem';
                            logsBtn.addEventListener('click', function(e) {
                                e.stopPropagation();
                                NexusAPI.get('/api/mcp/servers/' + encodeURIComponent(server.name) + '/logs').then(function(data) {
                                    var lines = data.lines || [];
                                    var text = lines.length ? lines.join('\n') : '(нет вывода)';
                                    var overlay = document.createElement('div');
                                    overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.7);display:flex;align-items:center;justify-content:center;z-index:9999';
                                    var box = document.createElement('div');
                                    box.style.cssText = 'background:#0e0e1a;border:1px solid rgba(255,82,82,0.3);border-radius:12px;padding:20px;max-width:700px;width:90%;max-height:70vh;display:flex;flex-direction:column;gap:12px';
                                    box.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center"><span style="font-size:0.85rem;font-weight:600;color:#ff5252">stderr: ' + _escHtml(server.name) + '</span><button style="background:none;border:none;color:#aaa;font-size:1.2rem;cursor:pointer">✕</button></div>' +
                                        '<pre style="flex:1;overflow:auto;font-size:0.75rem;color:#ccc;background:#060610;padding:12px;border-radius:8px;margin:0;white-space:pre-wrap;word-break:break-all">' + _escHtml(text) + '</pre>';
                                    box.querySelector('button').onclick = function() { document.body.removeChild(overlay); };
                                    overlay.onclick = function(ev) { if (ev.target === overlay) document.body.removeChild(overlay); };
                                    overlay.appendChild(box);
                                    document.body.appendChild(overlay);
                                }).catch(function(err) { console.error('MCP logs failed:', err); });
                            });
                            controls.appendChild(logsBtn);
                        }

                        var mcpToggle = createToggle(server.enabled !== false, function(enabled) {
                            NexusAPI.post('/api/mcp/servers/' + encodeURIComponent(server.name) + '/toggle', { enabled: enabled }).catch(function(e) {
                                console.error('MCP toggle failed:', e);
                            });
                            mcpToolsList.style.opacity = enabled ? '1' : '0.4';
                        });

                        controls.appendChild(reloadBtn);
                        controls.appendChild(mcpToggle);
                        header.appendChild(left);
                        header.appendChild(controls);
                        section.appendChild(header);

                        var mcpToolsList = document.createElement('div');
                        mcpToolsList.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;transition:opacity 0.2s';
                        if (server.enabled === false) mcpToolsList.style.opacity = '0.4';

                        (server.tools || []).forEach(function(toolName) {
                            var item = document.createElement('div');
                            item.style.cssText = 'padding:8px 12px;background:#0c0c14;border:1px solid rgba(167,139,250,0.1);border-radius:10px';
                            item.innerHTML = '<div style="font-size:0.88rem;margin-bottom:2px">' + _escHtml(toolName) + '</div>';
                            mcpToolsList.appendChild(item);
                        });

                        left.addEventListener('click', function() {
                            mcpToolsList.style.display = mcpToolsList.style.display === 'none' ? 'grid' : 'none';
                        });

                        section.appendChild(mcpToolsList);
                        content.appendChild(section);
                    });
                }
            } catch(mcpErr) {
                console.error('MCP servers fetch failed:', mcpErr);
            }

            if (!coreTools.length && !groups.length) {
                content.innerHTML = '<div class="text-muted">Нет инструментов</div>';
            }
        } catch(e) {
            content.innerHTML = '<div class="error-msg">' + _escHtml(e.message) + '</div>';
        }
    }

    async function renderModels(container) {
        container.innerHTML = '<h2 class="section-title">🔧 Модели</h2><div class="cards-grid" id="models-grid"></div>';
        const grid = container.querySelector('#models-grid');

        const providersCard = createCard('🤖 Провайдеры');
        showLoading(providersCard.body);

        const reloadBtn = document.createElement('button');
        reloadBtn.className = 'crud-btn-submit';
        reloadBtn.textContent = 'Перезагрузить конфиг';
        reloadBtn.style.cssText = 'font-size:0.75rem;padding:4px 10px';
        providersCard.header.appendChild(reloadBtn);
        grid.appendChild(providersCard.card);

        const routingCard = createCard('🗺 Маршрутизация');
        showLoading(routingCard.body);
        grid.appendChild(routingCard.card);

        async function reloadModels() {
            showLoading(providersCard.body);
            showLoading(routingCard.body);
            try {
                const data = await NexusAPI.get('/api/models');
                const providers = data.providers || {};
                const routing = data.routing || {};

                // Providers
                providersCard.body.innerHTML = '';
                const provNames = Object.keys(providers);
                if (provNames.length) {
                    provNames.forEach(function(name) {
                        const p = providers[name];
                        const item = document.createElement('div');
                        item.style.marginBottom = '14px';

                        const row = document.createElement('div');
                        row.className = 'provider-item';
                        row.innerHTML = '<span class="status-dot ' + (p.available ? 'active' : 'inactive') + '"></span>' +
                            '<span>' + _escHtml(name) + '</span>';
                        if (p.on_cooldown) {
                            row.innerHTML += '<span class="badge" style="margin-left:6px;background:rgba(255,68,102,0.1);color:#ff6680">cooldown</span>';
                        }
                        item.appendChild(row);

                        if (typeof p.quota === 'number') {
                            const quotaRow = document.createElement('div');
                            quotaRow.style.marginTop = '6px';
                            quotaRow.innerHTML = '<div style="display:flex;justify-content:space-between;font-size:0.8em;color:#666;margin-bottom:3px"><span>Квота</span><span>' + Math.round(p.quota) + '%</span></div>';
                            quotaRow.appendChild(createProgressBar(p.quota, true));
                            item.appendChild(quotaRow);
                        }

                        // Model chains
                        const chains = p.chains || {};
                        const chainKeys = Object.keys(chains);
                        if (chainKeys.length) {
                            const chainDiv = document.createElement('div');
                            chainDiv.style.cssText = 'margin-top:6px;font-size:0.78rem;color:#555';
                            chainKeys.forEach(function(tt) {
                                const models = chains[tt];
                                if (models && models.length) {
                                    chainDiv.innerHTML += '<span class="badge" style="margin-right:4px;margin-bottom:4px">' + _escHtml(tt) + '</span>';
                                }
                            });
                            item.appendChild(chainDiv);
                        }

                        providersCard.body.appendChild(item);
                    });
                } else {
                    showEmpty(providersCard.body, 'Нет провайдеров');
                }

                // Routing
                routingCard.body.innerHTML = '';
                const routeKeys = Object.keys(routing);
                if (routeKeys.length) {
                    const list = document.createElement('ul');
                    list.className = 'item-list';
                    routeKeys.forEach(function(tt) {
                        const li = document.createElement('li');
                        li.style.flexWrap = 'wrap';
                        li.innerHTML = '<span style="min-width:80px;color:#888">' + _escHtml(tt) + '</span>';
                        const pnames = routing[tt] || [];
                        pnames.forEach(function(pn) {
                            li.innerHTML += '<span class="badge" style="margin-left:4px">' + _escHtml(pn) + '</span>';
                        });
                        list.appendChild(li);
                    });
                    routingCard.body.appendChild(list);
                } else {
                    showEmpty(routingCard.body, 'Нет маршрутов');
                }
            } catch(e) {
                showError(providersCard.body, e.message);
                showError(routingCard.body, e.message);
            }
        }

        reloadBtn.addEventListener('click', async function() {
            reloadBtn.disabled = true;
            reloadBtn.textContent = '...';
            try {
                await NexusAPI.post('/api/models/reload');
                reloadBtn.textContent = '✓ Перезагружено';
                setTimeout(function() { reloadBtn.textContent = 'Перезагрузить конфиг'; reloadBtn.disabled = false; }, 2000);
                reloadModels();
            } catch(e) {
                reloadBtn.textContent = '! Ошибка';
                setTimeout(function() { reloadBtn.textContent = 'Перезагрузить конфиг'; reloadBtn.disabled = false; }, 2000);
            }
        });

        reloadModels();
    }

    // ── Mood chart ──────────────────────────────────────────────────
    async function renderMood(container) {
        container.innerHTML = '<h2 class="section-title">😊 Настроение</h2><div class="cards-grid" id="mood-grid"></div>';
        const grid = container.querySelector('#mood-grid');

        const chartCard = createCard('📈 График настроения (30 дней)');
        showLoading(chartCard.body);
        grid.appendChild(chartCard.card);

        const statsCard = createCard('📊 Статистика');
        showLoading(statsCard.body);
        grid.appendChild(statsCard.card);

        // Log mood card
        const logCard = createCard('✏️ Записать настроение');
        const logBody = logCard.body;
        logBody.innerHTML = '';
        const scoreWrap = document.createElement('div');
        scoreWrap.style.cssText = 'display:flex;gap:8px;justify-content:center;margin-bottom:12px';
        [1, 2, 3, 4, 5].forEach(function(s) {
            const btn = document.createElement('button');
            btn.className = 'mood-score-btn';
            btn.textContent = ['😞','😟','😐','😊','😄'][s - 1];
            btn.title = ['Очень плохо','Плохо','Нейтрально','Хорошо','Отлично'][s - 1];
            btn.dataset.score = s;
            btn.style.cssText = 'font-size:24px;background:none;border:2px solid var(--border);border-radius:8px;padding:8px;cursor:pointer;transition:border-color 0.15s';
            btn.addEventListener('click', function() {
                scoreWrap.querySelectorAll('.mood-score-btn').forEach(function(b) {
                    b.style.borderColor = 'var(--border)';
                });
                btn.style.borderColor = 'var(--cyan)';
                scoreWrap.dataset.selected = s;
            });
            scoreWrap.appendChild(btn);
        });
        logBody.appendChild(scoreWrap);

        const noteInput = document.createElement('input');
        noteInput.type = 'text';
        noteInput.placeholder = 'Заметка (необязательно)';
        noteInput.style.cssText = 'width:100%;box-sizing:border-box;padding:8px;background:var(--bg-input,#1a1a2e);border:1px solid var(--border);border-radius:6px;color:var(--text);font-size:13px;margin-bottom:10px';
        logBody.appendChild(noteInput);

        const saveBtn = document.createElement('button');
        saveBtn.textContent = 'Сохранить';
        saveBtn.style.cssText = 'background:var(--cyan);color:#000;border:none;border-radius:6px;padding:8px 20px;cursor:pointer;font-size:13px;font-weight:600';
        saveBtn.addEventListener('click', async function() {
            const score = parseInt(scoreWrap.dataset.selected || '0');
            if (!score) { NexusApp.showToast('Выберите настроение'); return; }
            try {
                await NexusAPI.post('/api/mood', { score, note: noteInput.value });
                noteInput.value = '';
                scoreWrap.dataset.selected = '';
                scoreWrap.querySelectorAll('.mood-score-btn').forEach(function(b) {
                    b.style.borderColor = 'var(--border)';
                });
                // Reload chart
                renderMood(container);
            } catch(e) {
                NexusApp.showToast('Ошибка сохранения');
            }
        });
        logBody.appendChild(saveBtn);
        grid.appendChild(logCard.card);

        // Fetch data
        try {
            const data = await NexusAPI.get('/api/mood?days=30');
            const entries = (data.entries || []).slice().reverse(); // oldest first

            if (entries.length === 0) {
                showEmpty(chartCard.body, 'Нет записей за последние 30 дней');
                showEmpty(statsCard.body, 'Нет данных');
                return;
            }

            // ── SVG chart ──
            chartCard.body.innerHTML = '';
            const W = 600, H = 160, PL = 28, PR = 12, PT = 12, PB = 24;
            const IW = W - PL - PR, IH = H - PT - PB;

            const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
            svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
            svg.setAttribute('preserveAspectRatio', 'xMidYMid meet');
            svg.style.cssText = 'width:100%;height:auto;display:block';

            function xPos(i) { return PL + (entries.length === 1 ? IW / 2 : (i / (entries.length - 1)) * IW); }
            function yPos(score) { return PT + IH - ((score - 1) / 4) * IH; }
            function scoreColor(score) {
                if (score <= 2) return 'var(--red)';
                if (score === 3) return 'var(--yellow)';
                return 'var(--green)';
            }

            // Y-axis grid lines + labels
            [1, 2, 3, 4, 5].forEach(function(s) {
                const y = yPos(s);
                const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
                line.setAttribute('x1', PL);
                line.setAttribute('y1', y);
                line.setAttribute('x2', W - PR);
                line.setAttribute('y2', y);
                line.setAttribute('stroke', 'rgba(255,255,255,0.06)');
                line.setAttribute('stroke-width', '1');
                svg.appendChild(line);

                const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
                label.setAttribute('x', PL - 4);
                label.setAttribute('y', y + 4);
                label.setAttribute('text-anchor', 'end');
                label.setAttribute('font-size', '9');
                label.setAttribute('fill', 'var(--text-muted)');
                label.textContent = s;
                svg.appendChild(label);
            });

            // Polyline path
            const points = entries.map(function(e, i) { return xPos(i) + ',' + yPos(e.score); }).join(' ');
            const poly = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
            poly.setAttribute('points', points);
            poly.setAttribute('fill', 'none');
            poly.setAttribute('stroke', 'var(--cyan)');
            poly.setAttribute('stroke-width', '1.5');
            poly.setAttribute('stroke-opacity', '0.5');
            svg.appendChild(poly);

            // Dots + tooltips
            entries.forEach(function(entry, i) {
                const cx = xPos(i), cy = yPos(entry.score);
                const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
                circle.setAttribute('cx', cx);
                circle.setAttribute('cy', cy);
                circle.setAttribute('r', '5');
                circle.setAttribute('fill', scoreColor(entry.score));
                circle.setAttribute('stroke', 'var(--bg-card)');
                circle.setAttribute('stroke-width', '1.5');
                circle.style.cursor = 'pointer';

                const dateStr = new Date(entry.created_at).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' });
                const labelMap = ['', 'Очень плохо', 'Плохо', 'Нейтрально', 'Хорошо', 'Отлично'];
                const tipText = dateStr + ': ' + entry.score + ' — ' + labelMap[entry.score] + (entry.note ? ' (' + entry.note + ')' : '');

                const title = document.createElementNS('http://www.w3.org/2000/svg', 'title');
                title.textContent = tipText;
                circle.appendChild(title);
                svg.appendChild(circle);
            });

            chartCard.body.appendChild(svg);

            // ── Stats ──
            statsCard.body.innerHTML = '';
            const scores = entries.map(function(e) { return e.score; });
            const avg = scores.reduce(function(a, b) { return a + b; }, 0) / scores.length;

            // Trend: compare last 7 vs previous 7
            const last7 = scores.slice(-7);
            const prev7 = scores.slice(-14, -7);
            const avgLast7 = last7.length ? last7.reduce(function(a, b) { return a + b; }, 0) / last7.length : 0;
            const avgPrev7 = prev7.length ? prev7.reduce(function(a, b) { return a + b; }, 0) / prev7.length : 0;
            const trendUp = prev7.length && avgLast7 > avgPrev7 + 0.2;
            const trendDown = prev7.length && avgLast7 < avgPrev7 - 0.2;
            const trendArrow = trendUp ? '↑' : trendDown ? '↓' : '→';
            const trendColor = trendUp ? 'var(--green)' : trendDown ? 'var(--red)' : 'var(--yellow)';

            // Streak: consecutive days with score >= 4
            let streak = 0;
            for (let i = scores.length - 1; i >= 0; i--) {
                if (scores[i] >= 4) streak++;
                else break;
            }

            const statItems = [
                { label: 'Среднее', value: avg.toFixed(1), color: scoreColor(Math.round(avg)) },
                { label: 'Тренд (7д)', value: trendArrow, color: trendColor },
                { label: 'Записей', value: entries.length, color: 'var(--cyan)' },
                { label: 'Хороших подряд', value: streak, color: 'var(--green)' }
            ];

            const statRow = document.createElement('div');
            statRow.style.cssText = 'display:grid;grid-template-columns:1fr 1fr;gap:12px';
            statItems.forEach(function(item) {
                const cell = document.createElement('div');
                cell.style.cssText = 'text-align:center;padding:8px;background:var(--bg-input,rgba(255,255,255,0.04));border-radius:8px';
                cell.innerHTML = '<div style="font-size:20px;font-weight:700;color:' + item.color + '">' + item.value + '</div>' +
                                 '<div style="font-size:11px;color:var(--text-muted);margin-top:2px">' + item.label + '</div>';
                statRow.appendChild(cell);
            });
            statsCard.body.appendChild(statRow);

        } catch(e) {
            showError(chartCard.body, e.message);
            showError(statsCard.body, e.message);
        }
    }

    // ── Habit Rules ──────────────────────────────────────────────────
    function _renderHabitRulesList(container, rules) {
        container.innerHTML = '';

        var toolbar = document.createElement('div');
        toolbar.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:0 20px;margin-bottom:16px';

        var title = document.createElement('h2');
        title.className = 'section-title';
        title.style.margin = '0';
        title.textContent = 'Правила привычек';
        toolbar.appendChild(title);

        var addBtn = document.createElement('button');
        addBtn.className = 'crud-add-btn';
        addBtn.textContent = '+ Новое правило';
        addBtn.addEventListener('click', function() { _renderHabitRuleEditor(container, null); });
        toolbar.appendChild(addBtn);
        container.appendChild(toolbar);

        if (!rules || !rules.length) {
            var empty = document.createElement('div');
            empty.style.cssText = 'padding:20px;color:var(--text-muted)';
            empty.textContent = 'Нет правил. Создайте первое!';
            container.appendChild(empty);
            return;
        }

        var grid = document.createElement('div');
        grid.className = 'cards-grid';

        rules.forEach(function(rule) {
            var card = document.createElement('div');
            card.className = 'card';

            var cardHeader = document.createElement('div');
            cardHeader.className = 'card-header';

            var nameEl = document.createElement('h3');
            nameEl.textContent = rule.name;
            cardHeader.appendChild(nameEl);

            var actions = document.createElement('div');
            actions.style.cssText = 'display:flex;align-items:center;gap:6px';

            var activeWrap = document.createElement('label');
            activeWrap.style.cssText = 'display:flex;align-items:center;gap:4px;cursor:pointer';
            var activeCheck = document.createElement('input');
            activeCheck.type = 'checkbox';
            activeCheck.checked = rule.active !== false;
            activeCheck.addEventListener('change', function() {
                NexusAPI.patch('/api/habits/rules/' + rule.id, { active: activeCheck.checked }).catch(function(e) {
                    console.error(e);
                    activeCheck.checked = !activeCheck.checked;
                });
            });
            var activeText = document.createElement('span');
            activeText.className = 'text-muted';
            activeText.style.fontSize = '0.78rem';
            activeText.textContent = 'вкл';
            activeWrap.appendChild(activeCheck);
            activeWrap.appendChild(activeText);
            actions.appendChild(activeWrap);

            var editBtn = document.createElement('button');
            editBtn.className = 'macro-edit-btn';
            editBtn.title = 'Редактировать';
            editBtn.textContent = '✏';
            editBtn.addEventListener('click', function() { _renderHabitRuleEditor(container, rule); });
            actions.appendChild(editBtn);

            var delBtn = document.createElement('button');
            delBtn.className = 'crud-del-btn';
            delBtn.title = 'Удалить';
            delBtn.textContent = '×';
            delBtn.addEventListener('click', async function() {
                if (!confirm('Удалить правило "' + rule.name + '"?')) return;
                try {
                    await NexusAPI.httpDelete('/api/habits/rules/' + rule.id);
                    _reloadHabitRules(container);
                } catch(e) {
                    alert('Ошибка: ' + (e.message || String(e)));
                }
            });
            actions.appendChild(delBtn);

            cardHeader.appendChild(actions);
            card.appendChild(cardHeader);

            var cardBody = document.createElement('div');
            cardBody.className = 'card-body';
            cardBody.innerHTML =
                '<div style="margin-bottom:6px"><span class="text-muted" style="font-size:11px">Паттерн:&nbsp;</span>' +
                '<code style="font-size:12px;color:var(--cyan)">' + _escHtml(rule.pattern) + '</code></div>' +
                '<div><span class="text-muted" style="font-size:11px">Топик:&nbsp;</span>' +
                '<span class="badge">' + _escHtml(rule.topic) + '</span></div>';
            card.appendChild(cardBody);
            grid.appendChild(card);
        });

        container.appendChild(grid);
    }

    function _renderHabitRuleEditor(container, rule) {
        var isEdit = !!rule;
        container.innerHTML = '';

        var wrap = document.createElement('div');
        wrap.className = 'macro-editor-wrap';

        var heading = document.createElement('h2');
        heading.className = 'section-title';
        heading.textContent = isEdit ? 'Редактировать правило' : 'Новое правило';
        wrap.appendChild(heading);

        var form = document.createElement('div');
        form.className = 'crud-form';

        function _field(labelText, placeholder, value, fieldName) {
            var label = document.createElement('label');
            label.className = 'macro-form-label';
            var span = document.createElement('span');
            span.className = 'macro-form-label-text';
            span.textContent = labelText;
            var input = document.createElement('input');
            input.className = 'crud-input macro-form-input';
            input.placeholder = placeholder;
            input.dataset.field = fieldName;
            if (value) input.value = value;
            label.appendChild(span);
            label.appendChild(input);
            form.appendChild(label);
        }

        _field('Название *', 'Моё правило', isEdit ? rule.name : '', 'name');
        _field('Regex паттерн *', 'например: гитар|музык|music', isEdit ? rule.pattern : '', 'pattern');
        _field('Топик *', 'например: music', isEdit ? rule.topic : '', 'topic');

        var activeLabel = document.createElement('label');
        activeLabel.className = 'macro-form-toggle';
        var activeCheck = document.createElement('input');
        activeCheck.type = 'checkbox';
        activeCheck.dataset.field = 'active';
        activeCheck.checked = isEdit ? (rule.active !== false) : true;
        var activeText = document.createElement('span');
        activeText.className = 'macro-form-toggle-text';
        activeText.textContent = 'Активно';
        activeLabel.appendChild(activeCheck);
        activeLabel.appendChild(activeText);
        form.appendChild(activeLabel);

        var errorEl = document.createElement('div');
        errorEl.className = 'macro-form-error';
        errorEl.style.display = 'none';
        form.appendChild(errorEl);

        var btnRow = document.createElement('div');
        btnRow.className = 'crud-form-actions';

        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'crud-btn-cancel';
        cancelBtn.textContent = 'Отмена';
        cancelBtn.addEventListener('click', function() { _reloadHabitRules(container); });

        var submitBtn = document.createElement('button');
        submitBtn.className = 'crud-btn-submit';
        submitBtn.textContent = isEdit ? 'Сохранить' : 'Создать';
        submitBtn.addEventListener('click', async function() {
            var name = form.querySelector('[data-field="name"]').value.trim();
            var pattern = form.querySelector('[data-field="pattern"]').value.trim();
            var topic = form.querySelector('[data-field="topic"]').value.trim();
            var active = form.querySelector('[data-field="active"]').checked;
            if (!name || !pattern || !topic) {
                errorEl.textContent = 'Заполните все обязательные поля.';
                errorEl.style.display = '';
                return;
            }
            errorEl.style.display = 'none';
            submitBtn.disabled = true;
            try {
                if (isEdit) {
                    await NexusAPI.patch('/api/habits/rules/' + rule.id, { name, pattern, topic, active });
                } else {
                    await NexusAPI.post('/api/habits/rules', { name, pattern, topic, active });
                }
                _reloadHabitRules(container);
            } catch(e) {
                errorEl.textContent = 'Ошибка: ' + (e.message || String(e));
                errorEl.style.display = '';
                submitBtn.disabled = false;
            }
        });

        btnRow.appendChild(cancelBtn);
        btnRow.appendChild(submitBtn);
        form.appendChild(btnRow);
        wrap.appendChild(form);
        container.appendChild(wrap);
    }

    async function _reloadHabitRules(container) {
        try {
            var data = await NexusAPI.get('/api/habits/rules');
            _renderHabitRulesList(container, data.rules || []);
        } catch(e) {
            container.innerHTML = '<div style="color:var(--red);padding:20px">Ошибка загрузки: ' + (e.message || String(e)) + '</div>';
        }
    }

    async function renderHabitRules(container) {
        container.innerHTML = '<div style="padding:20px;color:var(--text-muted)">Загрузка...</div>';
        await _reloadHabitRules(container);
    }

    // ── Home screen ─────────────────────────────────────────────────
    async function renderHome(container) {
        var home = document.createElement('div');
        home.className = 'home-container';

        // Weather widget
        var weather = document.createElement('div');
        weather.className = 'home-weather';
        weather.innerHTML = '<span class="home-weather-icon">🌤</span><span class="home-weather-text">Узнать погоду</span>';
        weather.addEventListener('click', function() {
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction('Какая сейчас погода?'); }, 100);
        });
        home.appendChild(weather);

        // Greeting
        var hour = new Date().getHours();
        var greetText = hour >= 5 && hour < 12 ? 'Доброе утро' :
                        hour >= 12 && hour < 18 ? 'Добрый день' :
                        hour >= 18 && hour < 23 ? 'Добрый вечер' : 'Доброй ночи';

        var greeting = document.createElement('h1');
        greeting.className = 'home-greeting';
        greeting.textContent = greetText;
        home.appendChild(greeting);

        var subtitle = document.createElement('p');
        subtitle.className = 'home-subtitle';
        subtitle.textContent = 'Чем могу помочь?';
        home.appendChild(subtitle);

        // Start chat button
        var startBtn = document.createElement('button');
        startBtn.className = 'home-start-btn';
        startBtn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg> Начать чат';
        startBtn.addEventListener('click', function() {
            NexusApp.navigate('chat');
        });
        home.appendChild(startBtn);

        // Recent sessions
        try {
            var data = await NexusAPI.get('/api/sessions');
            var sessions = (data.sessions || []).slice(0, 3);
            if (sessions.length > 0) {
                var title = document.createElement('div');
                title.className = 'home-sessions-title';
                title.textContent = 'Недавние сессии';
                home.appendChild(title);

                var grid = document.createElement('div');
                grid.className = 'home-sessions-grid';

                sessions.forEach(function(s) {
                    var card = document.createElement('div');
                    card.className = 'home-session-card';
                    card.addEventListener('click', function() {
                        NexusApp.navigate('chat');
                    });

                    var name = document.createElement('div');
                    name.className = 'home-session-name';
                    name.textContent = s.name || 'Новый чат';

                    var meta = document.createElement('div');
                    meta.className = 'home-session-meta';
                    meta.textContent = timeAgo(s.last_active || s.created_at);

                    var count = document.createElement('div');
                    count.className = 'home-session-count';
                    count.textContent = (s.message_count || 0) + ' сообщений';

                    card.appendChild(name);
                    card.appendChild(meta);
                    card.appendChild(count);
                    grid.appendChild(card);
                });
                home.appendChild(grid);
            }
        } catch(e) {
            console.error('Failed to load sessions for home:', e);
        }

        container.appendChild(home);
    }

    function _highlightCard(el) {
        if (!el) return;
        el.style.transition = 'box-shadow 0.3s ease';
        el.style.boxShadow = '0 0 0 2px rgba(0,229,200,0.5)';
        setTimeout(function() { el.style.boxShadow = ''; }, 1500);
    }

    function _updateProgressFill(fillId, pct) {
        var fill = document.getElementById(fillId);
        if (!fill) return;
        fill.style.width = Math.min(pct, 100) + '%';
        fill.className = 'progress-fill ' + (pct >= 85 ? 'red' : pct >= 60 ? 'yellow' : 'green');
    }

    function handleDashboardUpdate(section, data) {
        if (section === 'system') {
            var cpuFill = document.getElementById('sys-cpu-fill');
            if (!cpuFill) return;
            if (data.cpu_percent !== undefined) {
                _updateProgressFill('sys-cpu-fill', data.cpu_percent);
                var cpuVal = document.getElementById('sys-cpu-val');
                if (cpuVal) cpuVal.textContent = Number(data.cpu_percent) + '%';
            }
            if (data.ram_percent !== undefined) {
                _updateProgressFill('sys-ram-fill', data.ram_percent);
                var ramVal = document.getElementById('sys-ram-val');
                if (ramVal) ramVal.textContent = Number(data.ram_used_gb) + ' / ' + Number(data.ram_total_gb) + ' ГБ';
            }
            if (data.disk_percent !== undefined) {
                _updateProgressFill('sys-disk-fill', data.disk_percent);
                var diskVal = document.getElementById('sys-disk-val');
                if (diskVal) diskVal.textContent = Number(data.disk_percent) + '%';
            }
            _highlightCard(cpuFill.closest && cpuFill.closest('.card'));
        } else if (section === 'feeds') {
            var feedsCard = document.getElementById('feeds-recent-card');
            if (!feedsCard) return;
            _highlightCard(feedsCard);
        } else if (section === 'budget') {
            var statusGrid = document.getElementById('status-grid');
            if (statusGrid) _highlightCard(statusGrid.querySelector('.card'));
        }
    }

    async function renderHooks(container) {
        container.innerHTML = '';
        var c = createCard('Хуки');
        container.appendChild(c.card);
        try {
            var data = await NexusAPI.get('/api/hooks');
            var hooks = data.hooks || [];
            if (!hooks.length) { c.body.textContent = 'Нет хуков'; return; }
            hooks.forEach(function(h) {
                var row = document.createElement('div');
                row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--border)';
                var info = document.createElement('div');
                var name = document.createElement('strong');
                name.textContent = h.name;
                var evt = document.createElement('span');
                evt.style.cssText = 'margin-left:8px;color:var(--text-dim);font-size:0.85em';
                evt.textContent = h.event;
                info.appendChild(name);
                info.appendChild(evt);
                var toggle = createToggle(h.enabled, function(enabled) {
                    NexusAPI.post('/api/hooks/' + h.name + '/toggle', { enabled: enabled })
                        .catch(function() { renderHooks(container); });
                });
                row.appendChild(info);
                row.appendChild(toggle);
                c.body.appendChild(row);
            });
        } catch(e) { c.body.textContent = 'Ошибка загрузки хуков'; }
    }

    async function renderPipelines(container) {
        container.innerHTML = '';
        var c = createCard('Пайплайны');
        container.appendChild(c.card);
        try {
            var data = await NexusAPI.get('/api/pipelines');
            var pipelines = data.pipelines || [];
            if (!pipelines.length) { c.body.textContent = 'Нет пайплайнов'; return; }
            pipelines.forEach(function(p) {
                var row = document.createElement('div');
                row.style.cssText = 'padding:8px 0;border-bottom:1px solid var(--border)';
                var name = document.createElement('strong');
                name.textContent = p.name;
                var desc = document.createElement('div');
                desc.style.cssText = 'color:var(--text-dim);font-size:0.9em;margin-top:2px';
                desc.textContent = p.description + ' (' + p.stages + ' этапа)';
                row.appendChild(name);
                row.appendChild(desc);
                c.body.appendChild(row);
            });
        } catch(e) { c.body.textContent = 'Ошибка загрузки пайплайнов'; }
    }

    return { renderHome, renderStatus, renderNotes, renderFeeds, renderSymbiont, renderMemory, renderApps, renderTools, renderModels, renderMood, renderHabitRules, handleDashboardUpdate, renderHooks, renderPipelines };
})();
