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
        body.innerHTML = '<div class="error-msg">' + (msg || 'Ошибка загрузки') + '</div>';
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

            // CPU
            const cpuRow = document.createElement('div');
            cpuRow.style.marginBottom = '12px';
            cpuRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>CPU</span><span>' + data.cpu_percent + '%</span></div>';
            cpuRow.appendChild(createProgressBar(data.cpu_percent, true));
            sys.body.appendChild(cpuRow);

            // RAM
            const ramRow = document.createElement('div');
            ramRow.style.marginBottom = '12px';
            ramRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>RAM</span><span>' + data.ram_used_gb + ' / ' + data.ram_total_gb + ' ГБ</span></div>';
            ramRow.appendChild(createProgressBar(data.ram_percent, true));
            sys.body.appendChild(ramRow);

            // Disk
            const diskRow = document.createElement('div');
            diskRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>Диск</span><span>' + data.disk_percent + '%</span></div>';
            diskRow.appendChild(createProgressBar(data.disk_percent, true));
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
                info.body.innerHTML = '<div class="item-list"><div style="padding:6px 0">🛠 Инструментов: ' + data.tools_count + '</div></div>';
                grid.appendChild(info.card);
            }
        } catch(e) {
            showError(sys.body, e.message);
            showError(prov.body, e.message);
        }
    }

    async function renderNotes(container) {
        container.innerHTML = '<h2 class="section-title">📝 Заметки</h2>';

        // Reminders section below notes
        const wrapper = document.createElement('div');
        wrapper.className = 'cards-grid';
        wrapper.id = 'notes-reminders-grid';
        container.appendChild(wrapper);

        const active = createCard('📋 Активные');
        // Add "+" button in card header
        const addNoteBtn = document.createElement('button');
        addNoteBtn.className = 'crud-add-btn';
        addNoteBtn.textContent = '+';
        addNoteBtn.title = 'Добавить заметку';
        active.header.appendChild(addNoteBtn);
        showLoading(active.body);
        wrapper.appendChild(active.card);

        const done = createCard('✅ Выполненные');
        showLoading(done.body);
        wrapper.appendChild(done.card);

        const remCard = createCard('⏰ Напоминания');
        const addRemBtn = document.createElement('button');
        addRemBtn.className = 'crud-add-btn';
        addRemBtn.textContent = '+';
        addRemBtn.title = 'Добавить напоминание';
        remCard.header.appendChild(addRemBtn);
        showLoading(remCard.body);
        wrapper.appendChild(remCard.card);

        async function reloadNotes() {
            showLoading(active.body);
            showLoading(done.body);
            try {
                const data = await NexusAPI.get('/api/notes');
                const notes = data.notes || [];
                const activeNotes = notes.filter(function(n) { return !n.is_done; });
                const doneNotes = notes.filter(function(n) { return n.is_done; });

                active.body.innerHTML = '';

                // Inline create form (hidden by default)
                const createForm = document.createElement('div');
                createForm.className = 'crud-form hidden';
                createForm.innerHTML = '<input class="crud-input" placeholder="Название заметки" />' +
                    '<input class="crud-input" placeholder="Список (необязательно)" />' +
                    '<div class="crud-form-actions">' +
                    '<button class="crud-btn-submit">Добавить</button>' +
                    '<button class="crud-btn-cancel">Отмена</button>' +
                    '</div>';
                active.body.appendChild(createForm);

                addNoteBtn.onclick = function() {
                    createForm.classList.toggle('hidden');
                    if (!createForm.classList.contains('hidden')) {
                        createForm.querySelector('.crud-input').focus();
                    }
                };

                createForm.querySelector('.crud-btn-submit').onclick = async function() {
                    const title = createForm.querySelectorAll('.crud-input')[0].value.trim();
                    const listName = createForm.querySelectorAll('.crud-input')[1].value.trim() || 'default';
                    if (!title) return;
                    try {
                        await NexusAPI.post('/api/notes', { title: title, list_name: listName });
                        createForm.classList.add('hidden');
                        createForm.querySelectorAll('.crud-input').forEach(function(i) { i.value = ''; });
                        reloadNotes();
                    } catch(e) { console.error(e); }
                };

                createForm.querySelector('.crud-btn-cancel').onclick = function() {
                    createForm.classList.add('hidden');
                };

                if (activeNotes.length) {
                    const list = document.createElement('ul');
                    list.className = 'item-list';
                    activeNotes.forEach(function(n) {
                        const li = document.createElement('li');
                        const cb = document.createElement('input');
                        cb.type = 'checkbox';
                        cb.className = 'crud-checkbox';
                        cb.addEventListener('change', async function() {
                            try {
                                await NexusAPI.post('/api/notes/' + n.id + '/toggle');
                                reloadNotes();
                            } catch(e) { console.error(e); }
                        });
                        const titleSpan = document.createElement('span');
                        titleSpan.style.flex = '1';
                        titleSpan.textContent = n.title;
                        const delBtn = document.createElement('button');
                        delBtn.className = 'crud-del-btn';
                        delBtn.textContent = '×';
                        delBtn.title = 'Удалить';
                        delBtn.addEventListener('click', async function() {
                            try {
                                await NexusAPI.httpDelete('/api/notes/' + n.id);
                                reloadNotes();
                            } catch(e) { console.error(e); }
                        });
                        li.appendChild(cb);
                        li.appendChild(titleSpan);
                        if (n.list_name && n.list_name !== 'default') {
                            const badge = document.createElement('span');
                            badge.className = 'badge';
                            badge.textContent = n.list_name;
                            li.appendChild(badge);
                        }
                        li.appendChild(delBtn);
                        list.appendChild(li);
                    });
                    active.body.appendChild(list);
                } else {
                    const empty = document.createElement('div');
                    empty.className = 'text-muted';
                    empty.style.padding = '12px 0';
                    empty.textContent = 'Нет активных заметок';
                    active.body.appendChild(empty);
                }

                done.body.innerHTML = '';
                if (doneNotes.length) {
                    const list = document.createElement('ul');
                    list.className = 'item-list';
                    doneNotes.forEach(function(n) {
                        const li = document.createElement('li');
                        li.className = 'item-done';
                        const cb = document.createElement('input');
                        cb.type = 'checkbox';
                        cb.className = 'crud-checkbox';
                        cb.checked = true;
                        cb.addEventListener('change', async function() {
                            try {
                                await NexusAPI.post('/api/notes/' + n.id + '/toggle');
                                reloadNotes();
                            } catch(e) { console.error(e); }
                        });
                        const titleSpan = document.createElement('span');
                        titleSpan.style.flex = '1';
                        titleSpan.textContent = n.title;
                        const delBtn = document.createElement('button');
                        delBtn.className = 'crud-del-btn';
                        delBtn.textContent = '×';
                        delBtn.addEventListener('click', async function() {
                            try {
                                await NexusAPI.httpDelete('/api/notes/' + n.id);
                                reloadNotes();
                            } catch(e) { console.error(e); }
                        });
                        li.appendChild(cb);
                        li.appendChild(titleSpan);
                        li.appendChild(delBtn);
                        list.appendChild(li);
                    });
                    done.body.appendChild(list);
                } else {
                    showEmpty(done.body, 'Нет выполненных заметок');
                }
            } catch(e) {
                showError(active.body, e.message);
                showError(done.body, e.message);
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
        container.innerHTML = '<h2 class="section-title">🧠 Память</h2><div class="cards-grid" id="memory-grid"></div>';
        const grid = container.querySelector('#memory-grid');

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
        container.innerHTML = '<h2 class="section-title">📡 Контент-фиды</h2><div class="cards-grid" id="feeds-grid"></div>';
        const grid = container.querySelector('#feeds-grid');

        const controls = createCard('🎛 Управление фидами');
        showLoading(controls.body);
        grid.appendChild(controls.card);

        const recent = createCard('📰 Последний контент');
        showLoading(recent.body);
        grid.appendChild(recent.card);

        try {
            const [feedData, itemsData] = await Promise.all([
                NexusAPI.get('/api/feeds'),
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
                        NexusAPI.post('/api/feeds/' + encodeURIComponent(name) + '/toggle', { enabled: checked }).catch(console.error);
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
        container.innerHTML = '<h2 class="section-title">🤖 Симбионт</h2><div class="cards-grid" id="symbiont-grid"></div>';
        const grid = container.querySelector('#symbiont-grid');

        const mon = createCard('📡 Мониторы');
        showLoading(mon.body);
        grid.appendChild(mon.card);

        const alerts = createCard('⚠️ Алерты');
        showLoading(alerts.body);
        grid.appendChild(alerts.card);

        const habits = createCard('🧩 Привычки');
        showLoading(habits.body);
        grid.appendChild(habits.card);

        const mood = createCard('😊 Mood');
        showLoading(mood.body);
        grid.appendChild(mood.card);

        try {
            const [monData, alertsData, habitsData, moodData] = await Promise.all([
                NexusAPI.get('/api/monitors'),
                NexusAPI.get('/api/alerts?limit=10'),
                NexusAPI.get('/api/habits'),
                NexusAPI.get('/api/mood?days=30'),
            ]);

            // Monitors
            mon.body.innerHTML = '';
            const monitors = monData.monitors || [];
            if (monitors.length) {
                monitors.forEach(function(m) {
                    const item = document.createElement('div');
                    item.style.cssText = 'display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid rgba(255,255,255,0.04)';
                    const dot = document.createElement('span');
                    dot.className = 'status-dot ' + (m.enabled ? 'active' : 'inactive');
                    const nameSpan = document.createElement('span');
                    nameSpan.textContent = m.name;
                    const intervalSpan = document.createElement('span');
                    intervalSpan.className = 'text-muted';
                    intervalSpan.style.cssText = 'margin-left:auto;font-size:0.85em';
                    intervalSpan.textContent = 'каждые ' + (m.interval || '?') + ' мин';
                    item.appendChild(dot);
                    item.appendChild(nameSpan);
                    item.appendChild(intervalSpan);
                    item.appendChild(createToggle(m.enabled, function(checked) {
                        dot.className = 'status-dot ' + (checked ? 'active' : 'inactive');
                        NexusAPI.post('/api/monitors/' + encodeURIComponent(m.name) + '/toggle', { enabled: checked }).catch(console.error);
                    }));
                    mon.body.appendChild(item);
                });
            } else {
                showEmpty(mon.body, 'Мониторы не активны');
            }

            // Alerts
            alerts.body.innerHTML = '';
            const alertList = alertsData.alerts || [];
            if (alertList.length) {
                const list = document.createElement('ul');
                list.className = 'item-list';
                alertList.forEach(function(a) {
                    const li = document.createElement('li');
                    li.style.cssText = 'flex-direction:column;align-items:flex-start';
                    const topRow = document.createElement('div');
                    topRow.style.cssText = 'display:flex;align-items:center;width:100%;gap:8px';
                    const info = document.createElement('div');
                    info.style.flex = '1';
                    info.innerHTML = '<div>' + _escHtml(a.alert_key || a.monitor_type) + '</div><div class="text-muted" style="font-size:0.85em">' + timeAgo(a.created_at) + '</div>';
                    const delBtn = document.createElement('button');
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
                alerts.body.appendChild(list);
            } else {
                showEmpty(alerts.body, 'Нет алертов');
            }

            // Habits
            habits.body.innerHTML = '';
            const patternList = habitsData.habits || [];
            if (patternList.length) {
                const list = document.createElement('ul');
                list.className = 'item-list';
                patternList.forEach(function(p) {
                    const li = document.createElement('li');
                    li.innerHTML = '<span>' + _escHtml(p.pattern_type) + ': ' + _escHtml(p.pattern_key) + '</span><span class="text-muted" style="margin-left:auto">' + p.frequency + 'x (conf: ' + (p.confidence * 100).toFixed(0) + '%)</span>';
                    list.appendChild(li);
                });
                habits.body.appendChild(list);
            } else {
                showEmpty(habits.body, 'Привычки ещё не определены');
            }

            // Mood
            mood.body.innerHTML = '';
            const MOOD_EMOJI = ['', '😞', '😐', '🙂', '😊', '🤩'];
            // Quick mood input
            const moodBtns = document.createElement('div');
            moodBtns.className = 'mood-buttons';
            [1,2,3,4,5].forEach(function(score) {
                const btn = document.createElement('button');
                btn.className = 'mood-btn';
                btn.textContent = MOOD_EMOJI[score];
                btn.title = 'Score: ' + score;
                btn.addEventListener('click', function() {
                    NexusAPI.post('/api/mood', { score: score, note: '' }).then(function() {
                        renderSymbiont(container); // refresh
                    }).catch(console.error);
                });
                moodBtns.appendChild(btn);
            });
            mood.body.appendChild(moodBtns);

            const moodEntries = moodData.entries || [];
            if (moodEntries.length) {
                moodEntries.forEach(function(entry) {
                    const row = document.createElement('div');
                    row.className = 'mood-entry';
                    row.innerHTML = '<span>' + (MOOD_EMOJI[entry.score] || '?') + '</span><span class="text-muted" style="font-size:0.85em">' + timeAgo(entry.created_at) + '</span>';
                    if (entry.note) row.innerHTML += '<span class="text-muted"> — ' + _escHtml(entry.note) + '</span>';
                    mood.body.appendChild(row);
                });
            } else {
                const empty = document.createElement('div');
                empty.className = 'text-muted';
                empty.style.padding = '8px 0';
                empty.textContent = 'Нет записей';
                mood.body.appendChild(empty);
            }
        } catch(e) {
            showError(mon.body, e.message);
            showError(alerts.body, e.message);
            showError(habits.body, e.message);
            showError(mood.body, e.message);
        }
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
        container.innerHTML = '<h2 class="section-title">🛠 Инструменты</h2><div id="tools-content" style="padding:0 20px 20px"></div>';
        var content = container.querySelector('#tools-content');
        content.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';

        try {
            var data = await NexusAPI.get('/api/tools');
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
                            '<span style="font-size:0.75rem;color:#555">' + server.tools_count + ' tools</span>';

                        var controls = document.createElement('div');
                        controls.style.cssText = 'display:flex;align-items:center;gap:8px';

                        var reloadBtn = document.createElement('button');
                        reloadBtn.textContent = '↻';
                        reloadBtn.title = 'Reload';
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

    return { renderStatus, renderNotes, renderFeeds, renderSymbiont, renderMemory, renderApps, renderTools, renderModels };
})();
