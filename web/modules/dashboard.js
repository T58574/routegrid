/**
 * @module dashboard | Main dashboard sections: home, status, notes, memory, apps, tools, hooks, pipelines
 * @screen hub
 * @api GET /api/status, /api/notes, /api/reminders, /api/memories, /api/apps, /api/tools, /api/mcp/servers, /api/hooks, /api/pipelines
 * @deps nx-utils, nx-api
 */
window.NexusDashboard = (function() {

    // в”Ђв”Ђ Utility functions в”Ђв”Ђ

    function timeAgo(isoStr) {
        if (!isoStr) return 'вЂ”';
        var now = new Date();
        var date = new Date(isoStr);
        var diff = Math.floor((now - date) / 1000);
        if (diff < 60) return 'С‚РѕР»СЊРєРѕ С‡С‚Рѕ';
        if (diff < 3600) return Math.floor(diff / 60) + ' РјРёРЅ РЅР°Р·Р°Рґ';
        if (diff < 86400) return Math.floor(diff / 3600) + ' С‡ РЅР°Р·Р°Рґ';
        if (diff < 172800) return 'РІС‡РµСЂР°';
        return date.toLocaleDateString('ru-RU');
    }

    function createCard(title) {
        var card = NX.el('div', 'card');
        var header = NX.el('div', 'card-header');
        var h3 = NX.el('h3');
        h3.textContent = title;
        header.appendChild(h3);
        card.appendChild(header);
        var body = NX.el('div', 'card-body');
        card.appendChild(body);
        return { card: card, header: header, body: body };
    }

    function createProgressBar(percent, thresholds) {
        var wrap = NX.el('div', 'progress-bar');
        var fill = NX.el('div', 'progress-fill');
        fill.classList.add(thresholds
            ? (percent >= 85 ? 'red' : percent >= 60 ? 'yellow' : 'green')
            : 'cyan');
        fill.style.width = Math.min(percent, 100) + '%';
        wrap.appendChild(fill);
        return wrap;
    }

    function createToggle(enabled, onChange) {
        var label = NX.el('label', 'toggle');
        var input = NX.el('input');
        input.type = 'checkbox';
        input.checked = enabled;
        input.addEventListener('change', function() { onChange(this.checked); });
        var slider = NX.el('span', 'toggle-slider');
        label.appendChild(input);
        label.appendChild(slider);
        return label;
    }

    function showEmpty(body, msg) {
        body.innerHTML = '<div class="text-muted" style="padding:12px 0">' + msg + '</div>';
    }

    // в”Ђв”Ђ Section renderers в”Ђв”Ђ

    async function renderStatus(container) {
        container.innerHTML = '<h2 class="section-title">рџ“Љ РЎС‚Р°С‚СѓСЃ СЃРёСЃС‚РµРјС‹</h2><div class="cards-grid" id="status-grid"></div>';
        var grid = container.querySelector('#status-grid');

        var sys = createCard('рџ–Ґ РЎРёСЃС‚РµРјР°');
        sys.body.innerHTML = NX.loading();
        grid.appendChild(sys.card);

        var prov = createCard('рџ¤– РџСЂРѕРІР°Р№РґРµСЂС‹');
        prov.body.innerHTML = NX.loading();
        grid.appendChild(prov.card);

        try {
            var data = await NexusAPI.get('/api/status');
            sys.body.innerHTML = '';
            sys.card.dataset.section = 'system';

            var cpuRow = NX.el('div');
            cpuRow.style.marginBottom = '12px';
            cpuRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>CPU</span><span id="sys-cpu-val">' + Number(data.cpu_percent) + '%</span></div>';
            var cpuBar = createProgressBar(data.cpu_percent, true);
            cpuBar.querySelector('.progress-fill').id = 'sys-cpu-fill';
            cpuRow.appendChild(cpuBar);
            sys.body.appendChild(cpuRow);

            var ramRow = NX.el('div');
            ramRow.style.marginBottom = '12px';
            ramRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>RAM</span><span id="sys-ram-val">' + Number(data.ram_used_gb) + ' / ' + Number(data.ram_total_gb) + ' Р“Р‘</span></div>';
            var ramBar = createProgressBar(data.ram_percent, true);
            ramBar.querySelector('.progress-fill').id = 'sys-ram-fill';
            ramRow.appendChild(ramBar);
            sys.body.appendChild(ramRow);

            var diskRow = NX.el('div');
            diskRow.innerHTML = '<div style="display:flex;justify-content:space-between;margin-bottom:4px"><span>Р”РёСЃРє</span><span id="sys-disk-val">' + Number(data.disk_percent) + '%</span></div>';
            var diskBar = createProgressBar(data.disk_percent, true);
            diskBar.querySelector('.progress-fill').id = 'sys-disk-fill';
            diskRow.appendChild(diskBar);
            sys.body.appendChild(diskRow);

            prov.body.innerHTML = '';
            if (data.providers && data.providers.length) {
                var list = NX.el('div');
                data.providers.forEach(function(p) {
                    var item = NX.el('div', 'provider-item');
                    item.innerHTML = '<span class="status-dot ' + (p.available ? 'active' : 'inactive') + '"></span><span>' + NX.esc(p.name) + '</span>';
                    list.appendChild(item);
                });
                prov.body.appendChild(list);
            } else {
                showEmpty(prov.body, 'РќРµС‚ РїСЂРѕРІР°Р№РґРµСЂРѕРІ');
            }

            if (data.tools_count) {
                var info = createCard('в„№пёЏ РРЅС„РѕСЂРјР°С†РёСЏ');
                info.body.innerHTML = '<div class="item-list"><div style="padding:6px 0">рџ›  РРЅСЃС‚СЂСѓРјРµРЅС‚РѕРІ: ' + Number(data.tools_count) + '</div></div>';
                grid.appendChild(info.card);
            }
        } catch(e) {
            sys.body.innerHTML = NX.error(e.message);
            prov.body.innerHTML = NX.error(e.message);
        }
    }

    async function renderNotes(container) {
        container.innerHTML = '<h2 class="section-title">рџ“ќ Р—Р°РјРµС‚РєРё</h2>';

        var notesGrid = NX.el('div', 'notes-grid');
        notesGrid.id = 'notes-grid';
        container.appendChild(notesGrid);

        var remSection = NX.el('div', 'cards-grid');
        remSection.style.marginTop = '24px';
        var remCard = createCard('вЏ° РќР°РїРѕРјРёРЅР°РЅРёСЏ');
        var addRemBtn = NX.el('button', 'crud-add-btn');
        addRemBtn.textContent = '+';
        addRemBtn.title = 'Р”РѕР±Р°РІРёС‚СЊ РЅР°РїРѕРјРёРЅР°РЅРёРµ';
        remCard.header.appendChild(addRemBtn);
        remCard.body.innerHTML = NX.loading();
        remSection.appendChild(remCard.card);
        container.appendChild(remSection);

        var archiveToggle = NX.el('button', 'notes-archive-toggle');
        archiveToggle.innerHTML = 'рџ—‚ РђСЂС…РёРІ';
        container.appendChild(archiveToggle);

        var archiveSection = NX.el('div', 'notes-archive-section hidden');
        archiveSection.innerHTML = '<h3 class="notes-archive-title">рџ—‚ РђСЂС…РёРІ</h3>';
        var archiveGrid = NX.el('div', 'notes-grid');
        archiveSection.appendChild(archiveGrid);
        container.appendChild(archiveSection);

        archiveToggle.addEventListener('click', function() {
            var isHidden = archiveSection.classList.toggle('hidden');
            archiveToggle.classList.toggle('active', !isHidden);
            if (!isHidden) reloadArchive();
        });

        var fab = NX.el('button', 'notes-fab');
        fab.textContent = '+';
        fab.title = 'РќРѕРІР°СЏ Р·Р°РјРµС‚РєР°';
        container.appendChild(fab);
        fab.addEventListener('click', function() { openNoteModal(null); });

        var _saveTimer = null;
        var _currentNote = null;

        function openNoteModal(note) {
            _currentNote = note;

            var overlay = NX.el('div', 'note-modal-overlay');
            overlay.id = 'note-modal-overlay';
            var modal = NX.el('div', 'note-modal');

            var titleInput = NX.el('input', 'note-modal-title');
            titleInput.placeholder = 'Р—Р°РіРѕР»РѕРІРѕРє Р·Р°РјРµС‚РєРё';
            titleInput.value = note ? note.title : '';

            var status = NX.el('div', 'note-modal-status');
            status.textContent = note ? 'РЎРѕС…СЂР°РЅРµРЅРѕ' : '';

            var textarea = NX.el('textarea', 'note-modal-textarea');
            textarea.placeholder = 'РќР°С‡РЅРёС‚Рµ РїРёСЃР°С‚СЊ...';
            textarea.value = note ? (note.content || '') : '';

            var scheduleSave = NX.debounce(async function() {
                if (!_currentNote) return;
                status.textContent = 'РЎРѕС…СЂР°РЅСЏРµС‚СЃСЏ...';
                status.className = 'note-modal-status saving';
                try {
                    await NexusAPI.put('/api/notes/' + _currentNote.id, {
                        title: titleInput.value.trim() || 'Р‘РµР· РЅР°Р·РІР°РЅРёСЏ',
                        content: textarea.value
                    });
                    status.textContent = 'РЎРѕС…СЂР°РЅРµРЅРѕ';
                    status.className = 'note-modal-status saved';
                } catch(e) {
                    status.textContent = 'РћС€РёР±РєР° СЃРѕС…СЂР°РЅРµРЅРёСЏ';
                    status.className = 'note-modal-status error';
                }
            }, 2000);

            textarea.addEventListener('input', scheduleSave);
            titleInput.addEventListener('input', scheduleSave);

            var actions = NX.el('div', 'note-modal-actions');

            var deleteBtn = NX.el('button', 'note-modal-btn danger');
            deleteBtn.innerHTML = 'рџ—‘ РЈРґР°Р»РёС‚СЊ';
            var discussBtn = NX.el('button', 'note-modal-btn');
            discussBtn.innerHTML = 'рџ’¬ РћР±СЃСѓРґРёС‚СЊ СЃ РќРµРєСЃСѓСЃРѕРј';
            var archiveBtn = NX.el('button', 'note-modal-btn');
            archiveBtn.innerHTML = 'рџ“¦ Р’ Р°СЂС…РёРІ';

            if (note) {
                deleteBtn.addEventListener('click', async function() {
                    if (!confirm('РЈРґР°Р»РёС‚СЊ Р·Р°РјРµС‚РєСѓ В«' + (note.title || 'Р‘РµР· РЅР°Р·РІР°РЅРёСЏ') + 'В»?')) return;
                    try {
                        await NexusAPI.httpDelete('/api/notes/' + note.id);
                        closeModal();
                        reloadNotes();
                        reloadArchive();
                    } catch(e) { console.error(e); }
                });

                discussBtn.addEventListener('click', function() {
                    var text = 'РћР±СЃСѓРґРёРј РјРѕСЋ Р·Р°РјРµС‚РєСѓ:\n\n**' + (titleInput.value || note.title) + '**\n\n' + textarea.value;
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

                if (note.is_done) archiveBtn.innerHTML = 'рџ“¦ РР· Р°СЂС…РёРІР°';
            }

            actions.appendChild(deleteBtn);
            actions.appendChild(discussBtn);
            actions.appendChild(archiveBtn);

            var headerRow = NX.el('div', 'note-modal-header');
            headerRow.appendChild(titleInput);
            headerRow.appendChild(status);

            modal.appendChild(headerRow);
            modal.appendChild(textarea);

            if (note) {
                modal.appendChild(actions);
            } else {
                var createActions = NX.el('div', 'note-modal-actions');
                var createBtn = NX.el('button', 'note-modal-btn primary');
                createBtn.textContent = 'РЎРѕР·РґР°С‚СЊ';
                createBtn.addEventListener('click', async function() {
                    var t = titleInput.value.trim();
                    if (!t) { titleInput.focus(); return; }
                    try {
                        await NexusAPI.post('/api/notes', { title: t, content: textarea.value });
                        closeModal();
                        reloadNotes();
                    } catch(e) { console.error(e); }
                });
                var cancelBtn = NX.el('button', 'note-modal-btn');
                cancelBtn.textContent = 'РћС‚РјРµРЅР°';
                cancelBtn.addEventListener('click', closeModal);
                createActions.appendChild(cancelBtn);
                createActions.appendChild(createBtn);
                modal.appendChild(createActions);
            }

            overlay.appendChild(modal);
            document.body.appendChild(overlay);

            if (window.NexusCopilot) NexusCopilot.attach(textarea, 'note');

            if (note) { textarea.focus(); } else { titleInput.focus(); }

            overlay.addEventListener('click', function(e) {
                if (e.target === overlay) closeModal();
            });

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
            var overlay = document.getElementById('note-modal-overlay');
            if (overlay) {
                if (overlay._onKey) document.removeEventListener('keydown', overlay._onKey);
                overlay.classList.add('closing');
                setTimeout(function() { overlay.remove(); }, 150);
            }
            _currentNote = null;
        }

        function renderNoteCard(note, targetGrid) {
            var card = NX.el('div', 'note-card');
            var title = NX.el('div', 'note-card-title');
            title.textContent = note.title || 'Р‘РµР· РЅР°Р·РІР°РЅРёСЏ';
            var preview = NX.el('div', 'note-card-preview');
            preview.textContent = note.content ? note.content.substring(0, 200) : '';
            var date = NX.el('div', 'note-card-date');
            date.textContent = timeAgo(note.updated_at || note.created_at);
            card.appendChild(title);
            if (note.content) card.appendChild(preview);
            card.appendChild(date);
            card.addEventListener('click', function() { openNoteModal(note); });
            targetGrid.appendChild(card);
        }

        async function reloadNotes() {
            notesGrid.innerHTML = NX.loading();
            try {
                var data = await NexusAPI.get('/api/notes?archived=0');
                var notes = data.notes || [];
                notesGrid.innerHTML = '';
                if (notes.length) {
                    notes.forEach(function(n) { renderNoteCard(n, notesGrid); });
                } else {
                    notesGrid.innerHTML = '<div class="notes-empty">РќРµС‚ Р·Р°РјРµС‚РѕРє. РќР°Р¶РјРёС‚Рµ + С‡С‚РѕР±С‹ СЃРѕР·РґР°С‚СЊ.</div>';
                }
            } catch(e) {
                notesGrid.innerHTML = NX.error(e.message || 'РћС€РёР±РєР° Р·Р°РіСЂСѓР·РєРё');
            }
        }

        async function reloadArchive() {
            archiveGrid.innerHTML = NX.loading();
            try {
                var data = await NexusAPI.get('/api/notes?archived=1');
                var notes = data.notes || [];
                archiveGrid.innerHTML = '';
                if (notes.length) {
                    notes.forEach(function(n) { renderNoteCard(n, archiveGrid); });
                } else {
                    archiveGrid.innerHTML = '<div class="notes-empty">РђСЂС…РёРІ РїСѓСЃС‚</div>';
                }
            } catch(e) {
                archiveGrid.innerHTML = NX.error(e.message || 'РћС€РёР±РєР°');
            }
        }

        async function reloadReminders() {
            remCard.body.innerHTML = NX.loading();
            try {
                var data = await NexusAPI.get('/api/reminders');
                var reminders = (data.reminders || []).filter(function(r) { return !r.is_done; });
                remCard.body.innerHTML = '';

                var createForm = NX.el('div', 'crud-form hidden');
                createForm.innerHTML = '<input class="crud-input" placeholder="РўРµРєСЃС‚ РЅР°РїРѕРјРёРЅР°РЅРёСЏ" />' +
                    '<input class="crud-input" type="datetime-local" />' +
                    '<input class="crud-input" placeholder="РџРѕРІС‚РѕСЂ (cron), РЅР°РїСЂ. 0 9 * * *" />' +
                    '<div class="crud-form-actions">' +
                    '<button class="crud-btn-submit">Р”РѕР±Р°РІРёС‚СЊ</button>' +
                    '<button class="crud-btn-cancel">РћС‚РјРµРЅР°</button>' +
                    '</div>';
                remCard.body.appendChild(createForm);

                addRemBtn.onclick = function() {
                    createForm.classList.toggle('hidden');
                    if (!createForm.classList.contains('hidden')) createForm.querySelector('.crud-input').focus();
                };

                createForm.querySelector('.crud-btn-submit').onclick = async function() {
                    var inputs = createForm.querySelectorAll('.crud-input');
                    var text = inputs[0].value.trim();
                    var dtVal = inputs[1].value;
                    var cron = inputs[2].value.trim();
                    if (!text || !dtVal) return;
                    var remindAt = new Date(dtVal).toISOString().slice(0, 19);
                    var body = { text: text, remind_at: remindAt };
                    if (cron) body.cron = cron;
                    try {
                        await NexusAPI.post('/api/reminders', body);
                        createForm.classList.add('hidden');
                        inputs.forEach(function(i) { i.value = ''; });
                        reloadReminders();
                    } catch(e) { console.error(e); }
                };

                createForm.querySelector('.crud-btn-cancel').onclick = function() {
                    createForm.classList.add('hidden');
                };

                if (reminders.length) {
                    var list = NX.el('ul', 'item-list');
                    reminders.forEach(function(r) {
                        var li = NX.el('li');
                        var info = NX.el('span');
                        info.style.flex = '1';
                        var timeStr = r.remind_at || '';
                        try {
                            timeStr = new Date(r.remind_at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
                        } catch(_) {}
                        info.innerHTML = NX.esc(r.text) + ' <span class="text-muted" style="font-size:0.85em">' + NX.esc(timeStr) + '</span>';
                        if (r.repeat_cron) info.innerHTML += ' <span class="badge">в†є</span>';
                        var delBtn = NX.el('button', 'crud-del-btn');
                        delBtn.textContent = 'Г—';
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
                    var empty = NX.el('div', 'text-muted');
                    empty.style.padding = '12px 0';
                    empty.textContent = 'РќРµС‚ Р°РєС‚РёРІРЅС‹С… РЅР°РїРѕРјРёРЅР°РЅРёР№';
                    remCard.body.appendChild(empty);
                }
            } catch(e) {
                remCard.body.innerHTML = NX.error(e.message);
            }
        }

        reloadNotes();
        reloadReminders();
    }

    async function renderMemory(container) {
        container.innerHTML =
            '<div class="section-header-row">' +
                '<h2 class="section-title">рџ§  РџР°РјСЏС‚СЊ</h2>' +
                '<button class="what-is-btn" id="memory-explain-btn">вќ“ Р§С‚Рѕ СЌС‚Рѕ?</button>' +
            '</div>' +
            '<div class="cards-grid" id="memory-grid"></div>';
        var grid = container.querySelector('#memory-grid');

        container.querySelector('#memory-explain-btn').addEventListener('click', function() {
            NexusApp.navigate('chat');
            setTimeout(function() {
                NexusChat.sendQuickAction('РћР±СЉСЏСЃРЅРё РјРЅРµ СЃРёСЃС‚РµРјСѓ РїР°РјСЏС‚Рё NEXUS: РєР°Рє СЂР°Р±РѕС‚Р°РµС‚ SQLite + FTS5, С‡С‚Рѕ С…СЂР°РЅРёС‚СЃСЏ РІ С‚Р°Р±Р»РёС†Р°С…, РєР°Рє РёСЃРїРѕР»СЊР·СѓРµС‚СЃСЏ РІ РєРѕРЅС‚РµРєСЃС‚Рµ СЂР°Р·РіРѕРІРѕСЂР°, Рё С‡С‚Рѕ С‚Р°РєРѕРµ РіСЂР°С„ Р·РЅР°РЅРёР№.');
            }, 100);
        });

        var searchCard = createCard('рџ”Ќ РџРѕРёСЃРє РїР°РјСЏС‚Рё');
        grid.appendChild(searchCard.card);
        var saveCard = createCard('рџ’ѕ Р—Р°РїРѕРјРЅРёС‚СЊ');
        grid.appendChild(saveCard.card);

        searchCard.body.innerHTML = '';
        var searchRow = NX.el('div');
        searchRow.style.cssText = 'display:flex;gap:8px;margin-bottom:12px';
        var searchInput = NX.el('input', 'crud-input');
        searchInput.style.flex = '1';
        searchInput.placeholder = 'РџРѕРёСЃРє РїРѕ РїР°РјСЏС‚Рё...';
        var searchBtn = NX.el('button', 'crud-btn-submit');
        searchBtn.textContent = 'РќР°Р№С‚Рё';
        searchRow.appendChild(searchInput);
        searchRow.appendChild(searchBtn);
        var resultsDiv = NX.el('div');
        resultsDiv.id = 'memory-results';
        searchCard.body.appendChild(searchRow);
        searchCard.body.appendChild(resultsDiv);

        async function doSearch() {
            var q = searchInput.value.trim();
            if (!q) return;
            resultsDiv.innerHTML = NX.loading();
            try {
                var data = await NexusAPI.get('/api/memories?q=' + encodeURIComponent(q));
                var items = Array.isArray(data) ? data : (data.memories || []);
                if (!items.length) {
                    resultsDiv.innerHTML = '<div class="text-muted" style="padding:8px 0">РќРёС‡РµРіРѕ РЅРµ РЅР°Р№РґРµРЅРѕ</div>';
                    return;
                }
                var list = NX.el('ul', 'item-list');
                items.forEach(function(m) {
                    var li = NX.el('li');
                    li.style.cssText = 'flex-direction:column;align-items:flex-start;gap:4px';
                    var topRow = NX.el('div');
                    topRow.style.cssText = 'display:flex;align-items:flex-start;width:100%;gap:8px';
                    var content = NX.el('div');
                    content.style.flex = '1';
                    content.textContent = m.content || m.text || JSON.stringify(m);
                    var delBtn = NX.el('button', 'crud-del-btn');
                    delBtn.textContent = 'Г—';
                    delBtn.title = 'РЈРґР°Р»РёС‚СЊ';
                    delBtn.addEventListener('click', async function() {
                        try {
                            await NexusAPI.httpDelete('/api/memories/' + m.id);
                            doSearch();
                        } catch(e) { console.error(e); }
                    });
                    topRow.appendChild(content);
                    topRow.appendChild(delBtn);
                    var meta = NX.el('div', 'text-muted');
                    meta.style.fontSize = '0.82em';
                    if (m.category) meta.innerHTML = NX.badge(m.category).outerHTML;
                    if (m.created_at) meta.innerHTML += ' ' + timeAgo(m.created_at);
                    li.appendChild(topRow);
                    li.appendChild(meta);
                    list.appendChild(li);
                });
                resultsDiv.innerHTML = '';
                resultsDiv.appendChild(list);
            } catch(e) {
                resultsDiv.innerHTML = NX.error(e.message);
            }
        }

        searchBtn.addEventListener('click', doSearch);
        searchInput.addEventListener('keydown', function(e) { if (e.key === 'Enter') doSearch(); });

        saveCard.body.innerHTML = '';
        var textarea = NX.el('textarea', 'crud-input');
        textarea.style.cssText = 'width:100%;min-height:80px;resize:vertical;margin-bottom:8px';
        textarea.placeholder = 'Р§С‚Рѕ Р·Р°РїРѕРјРЅРёС‚СЊ?';
        var saveBtn = NX.el('button', 'crud-btn-submit');
        saveBtn.textContent = 'Р—Р°РїРѕРјРЅРёС‚СЊ';
        var saveMsg = NX.el('div');
        saveMsg.style.cssText = 'margin-top:8px;font-size:0.85em';

        saveBtn.addEventListener('click', async function() {
            var text = textarea.value.trim();
            if (!text) return;
            saveBtn.disabled = true;
            saveMsg.textContent = '';
            try {
                await NexusAPI.post('/api/remember', { text: text });
                textarea.value = '';
                saveMsg.style.color = '#00e5c8';
                saveMsg.textContent = 'Р—Р°РїРѕРјРЅРµРЅРѕ!';
            } catch(e) {
                saveMsg.style.color = '#ff4466';
                saveMsg.textContent = 'РћС€РёР±РєР°: ' + e.message;
            } finally {
                saveBtn.disabled = false;
                setTimeout(function() { saveMsg.textContent = ''; }, 3000);
            }
        });

        saveCard.body.appendChild(textarea);
        saveCard.body.appendChild(saveBtn);
        saveCard.body.appendChild(saveMsg);
    }

    function _addCardDesc(header, text) {
        var h3 = header.querySelector('h3');
        var group = NX.el('div', 'card-title-group');
        header.insertBefore(group, h3);
        group.appendChild(h3);
        var desc = NX.el('div', 'card-desc text-muted');
        desc.textContent = text;
        group.appendChild(desc);
    }


    async function renderApps(container) {
        container.innerHTML = '<h2 class="section-title">рџ“¦ РџСЂРёР»РѕР¶РµРЅРёСЏ</h2><div id="apps-content" style="padding:0 20px 20px"></div>';
        var content = container.querySelector('#apps-content');
        content.innerHTML = NX.loading();

        try {
            var data = await NexusAPI.get('/api/apps');
            var categories = data.categories || {};
            var catKeys = Object.keys(categories);
            content.innerHTML = '';

            if (!catKeys.length) {
                content.innerHTML = '<div class="text-muted">РќРµС‚ РїСЂРёР»РѕР¶РµРЅРёР№</div>';
                return;
            }

            var CAT_LABELS = {
                browser: 'рџЊђ Р‘СЂР°СѓР·РµСЂС‹', editor: 'рџ“ќ Р РµРґР°РєС‚РѕСЂС‹', terminal: 'рџ’» РўРµСЂРјРёРЅР°Р»С‹',
                media: 'рџЋµ РњРµРґРёР°', chat: 'рџ’¬ РњРµСЃСЃРµРЅРґР¶РµСЂС‹', game: 'рџЋ® РРіСЂС‹',
                dev: 'рџ”§ Р Р°Р·СЂР°Р±РѕС‚РєР°', utility: 'рџ›  РЈС‚РёР»РёС‚С‹', other: 'рџ“Ѓ РџСЂРѕС‡РµРµ',
            };

            catKeys.sort().forEach(function(cat) {
                var apps = categories[cat];
                if (!apps || !apps.length) return;

                var section = NX.el('div');
                section.style.marginBottom = '16px';

                var header = NX.el('div');
                header.style.cssText = 'font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#00e5c8;margin-bottom:10px;cursor:pointer;user-select:none';
                header.textContent = CAT_LABELS[cat] || cat;

                var list = NX.el('div');
                list.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px';

                apps.forEach(function(app) {
                    var item = NX.el('div');
                    item.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:8px 12px;background:#0c0c14;border:1px solid rgba(255,255,255,0.06);border-radius:10px;gap:8px';
                    var nameSpan = NX.el('span');
                    nameSpan.style.cssText = 'flex:1;font-size:0.88rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
                    nameSpan.textContent = app.name;
                    if (!app.installed) nameSpan.style.color = '#555';

                    var launchBtn = NX.el('button', 'crud-btn-submit');
                    launchBtn.style.padding = '4px 10px';
                    launchBtn.style.fontSize = '0.78rem';
                    launchBtn.style.whiteSpace = 'nowrap';
                    launchBtn.textContent = 'в–¶';
                    launchBtn.title = 'Р—Р°РїСѓСЃС‚РёС‚СЊ ' + app.name;
                    launchBtn.disabled = !app.installed;

                    launchBtn.addEventListener('click', async function() {
                        launchBtn.disabled = true;
                        launchBtn.textContent = 'вЂ¦';
                        try {
                            await NexusAPI.post('/api/apps/' + encodeURIComponent(app.id) + '/launch');
                            launchBtn.textContent = 'вњ“';
                            setTimeout(function() { launchBtn.textContent = 'в–¶'; launchBtn.disabled = false; }, 2000);
                        } catch(e) {
                            launchBtn.textContent = '!';
                            setTimeout(function() { launchBtn.textContent = 'в–¶'; launchBtn.disabled = false; }, 2000);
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
            content.innerHTML = NX.error(e.message);
        }
    }

    async function renderTools(container) {
        container.innerHTML =
            '<div class="section-header-row" style="padding:0 20px">' +
                '<h2 class="section-title">рџ›  Рнструменты</h2>' +
                '<button class="what-is-btn" id="tools-explain-btn">❓ Что это?</button>' +
            '</div>' +
            '<div id="tools-content" style="padding:0 20px 20px"></div>';
        var content = container.querySelector('#tools-content');
        var _toolsData = null;

        container.querySelector('#tools-explain-btn').addEventListener('click', function() {
            var toolCount = 0, groupCount = 0;
            if (_toolsData) {
                toolCount = (_toolsData.core || []).length + (_toolsData.groups || []).reduce(function(acc, g) { return acc + (g.tools || []).length; }, 0);
                groupCount = (_toolsData.groups || []).length;
            }
            NexusApp.navigate('chat');
            setTimeout(function() {
                NexusChat.sendQuickAction(toolCount
                    ? 'Объясни мне систему инструментов NEXUS: ' + toolCount + ' инструментов в ' + groupCount + ' группах. Какие есть и для чего.'
                    : 'Объясни мне систему инструментов NEXUS: какие группы инструментов есть, для чего они нужны и как их включать.');
            }, 100);
        });
        content.innerHTML = NX.loading();

        try {
            var data = await NexusAPI.get('/api/tools');
            _toolsData = data;
            content.innerHTML = '';

            var coreTools = data.core || [];
            if (coreTools.length) {
                var coreSection = NX.el('div');
                coreSection.style.marginBottom = '24px';
                coreSection.innerHTML = '<div style="display:flex;align-items:center;gap:8px;margin-bottom:12px"><span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#00e5c8">Базовые инструменты</span><span class="badge" style="background:rgba(0,229,200,0.1);color:#00e5c8">всегда активны</span></div>';
                var coreGrid = NX.el('div');
                coreGrid.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px';
                coreTools.forEach(function(tool) {
                    var item = NX.el('div');
                    item.style.cssText = 'padding:8px 12px;background:#0c0c14;border:1px solid rgba(255,255,255,0.06);border-radius:10px';
                    item.innerHTML = '<div style="font-size:0.88rem;margin-bottom:2px">' + NX.esc(tool.name) + '</div>' +
                        '<div style="font-size:0.75rem;color:#555;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + NX.esc(tool.description) + '</div>';
                    coreGrid.appendChild(item);
                });
                coreSection.appendChild(coreGrid);
                content.appendChild(coreSection);
            }

            var groups = data.groups || [];
            groups.forEach(function(group) {
                var section = NX.el('div');
                section.style.marginBottom = '20px';

                var header = NX.el('div');
                header.style.cssText = 'display:flex;align-items:center;justify-content:space-between;margin-bottom:10px';

                var left = NX.el('div');
                left.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none';
                left.innerHTML = '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#00e5c8">' + NX.esc(group.name) + '</span>' +
                    '<span style="font-size:0.75rem;color:#555">' + NX.esc(group.description) + '</span>';

                var toolsList = NX.el('div');
                toolsList.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;transition:opacity 0.2s';
                if (!group.enabled) toolsList.style.opacity = '0.4';

                var toggle = createToggle(group.enabled, function(enabled) {
                    NexusAPI.post('/api/tools/groups/' + encodeURIComponent(group.name) + '/toggle', { enabled: enabled }).catch(function(e) {
                        console.error('Toggle failed:', e);
                    });
                    toolsList.style.opacity = enabled ? '1' : '0.4';
                });

                header.appendChild(left);
                header.appendChild(toggle);
                section.appendChild(header);

                (group.tools || []).forEach(function(tool) {
                    var item = NX.el('div');
                    item.style.cssText = 'padding:8px 12px;background:#0c0c14;border:1px solid rgba(255,255,255,0.06);border-radius:10px';
                    item.innerHTML = '<div style="font-size:0.88rem;margin-bottom:2px">' + NX.esc(tool.name) + '</div>' +
                        '<div style="font-size:0.75rem;color:#555;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + NX.esc(tool.description) + '</div>';
                    toolsList.appendChild(item);
                });

                left.addEventListener('click', function() {
                    toolsList.style.display = toolsList.style.display === 'none' ? 'grid' : 'none';
                });

                section.appendChild(toolsList);
                content.appendChild(section);
            });

            try {
                var mcpData = await NexusAPI.get('/api/mcp/servers');
                var mcpServers = mcpData.servers || [];
                if (mcpServers.length) {
                    var mcpHeader = NX.el('div');
                    mcpHeader.style.cssText = 'display:flex;align-items:center;gap:8px;margin:24px 0 12px';
                    mcpHeader.innerHTML = '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#a78bfa">MCP Серверы</span>' +
                        '<span class="badge" style="background:rgba(167,139,250,0.1);color:#a78bfa">внешние</span>';
                    content.appendChild(mcpHeader);

                    mcpServers.forEach(function(server) {
                        var section = NX.el('div');
                        section.style.marginBottom = '20px';

                        var header = NX.el('div');
                        header.style.cssText = 'display:flex;align-items:center;justify-content:space-between;margin-bottom:10px';

                        var left = NX.el('div');
                        left.style.cssText = 'display:flex;align-items:center;gap:8px;cursor:pointer;user-select:none';
                        var statusDot = server.connected
                            ? '<span style="width:6px;height:6px;border-radius:50%;background:#00e676;display:inline-block"></span>'
                            : '<span style="width:6px;height:6px;border-radius:50%;background:#ff5252;display:inline-block"></span>';
                        left.innerHTML = statusDot +
                            '<span style="font-size:0.7rem;font-weight:600;text-transform:uppercase;letter-spacing:1.5px;color:#a78bfa">' + NX.esc(server.name) + '</span>' +
                            '<span class="badge" style="background:rgba(255,255,255,0.05);color:#777;font-size:0.65rem">' + NX.esc(server.transport) + '</span>' +
                            '<span style="font-size:0.75rem;color:#555">' + Number(server.tools_count) + ' tools</span>';

                        var controls = NX.el('div');
                        controls.style.cssText = 'display:flex;align-items:center;gap:8px';

                        var reloadBtn = NX.el('button');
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
                            var logsBtn = NX.el('button');
                            logsBtn.textContent = 'stderr';
                            logsBtn.title = 'Посмотреть stderr лог сервера';
                            logsBtn.style.cssText = 'background:none;border:1px solid rgba(255,82,82,0.3);color:#ff5252;border-radius:6px;padding:2px 8px;cursor:pointer;font-size:0.72rem';
                            logsBtn.addEventListener('click', function(e) {
                                e.stopPropagation();
                                NexusAPI.get('/api/mcp/servers/' + encodeURIComponent(server.name) + '/logs').then(function(logData) {
                                    var lines = logData.lines || [];
                                    var text = lines.length ? lines.join('\n') : '(нет вывода)';
                                    var overlay = NX.el('div');
                                    overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.7);display:flex;align-items:center;justify-content:center;z-index:9999';
                                    var box = NX.el('div');
                                    box.style.cssText = 'background:#0e0e1a;border:1px solid rgba(255,82,82,0.3);border-radius:12px;padding:20px;max-width:700px;width:90%;max-height:70vh;display:flex;flex-direction:column;gap:12px';
                                    box.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center"><span style="font-size:0.85rem;font-weight:600;color:#ff5252">stderr: ' + NX.esc(server.name) + '</span><button style="background:none;border:none;color:#aaa;font-size:1.2rem;cursor:pointer">✕</button></div>' +
                                        '<pre style="flex:1;overflow:auto;font-size:0.75rem;color:#ccc;background:#060610;padding:12px;border-radius:8px;margin:0;white-space:pre-wrap;word-break:break-all">' + NX.esc(text) + '</pre>';
                                    box.querySelector('button').onclick = function() { document.body.removeChild(overlay); };
                                    overlay.onclick = function(ev) { if (ev.target === overlay) document.body.removeChild(overlay); };
                                    overlay.appendChild(box);
                                    document.body.appendChild(overlay);
                                }).catch(function(err) { console.error('MCP logs failed:', err); });
                            });
                            controls.appendChild(logsBtn);
                        }

                        var mcpToolsList = NX.el('div');
                        mcpToolsList.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;transition:opacity 0.2s';
                        if (server.enabled === false) mcpToolsList.style.opacity = '0.4';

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

                        (server.tools || []).forEach(function(toolName) {
                            var item = NX.el('div');
                            item.style.cssText = 'padding:8px 12px;background:#0c0c14;border:1px solid rgba(167,139,250,0.1);border-radius:10px';
                            item.innerHTML = '<div style="font-size:0.88rem;margin-bottom:2px">' + NX.esc(toolName) + '</div>';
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
            content.innerHTML = NX.error(e.message);
        }
    }

    function _renderHabitRuleEditor(container, rule) {
        var isEdit = !!rule;
        container.innerHTML = '';

        var wrap = NX.el('div', 'macro-editor-wrap');
        var heading = NX.el('h2', 'section-title');
        heading.textContent = isEdit ? 'Редактировать правило' : 'Новое правило';
        wrap.appendChild(heading);

        var form = NX.el('div', 'crud-form');

        function _field(labelText, placeholder, value, fieldName) {
            var label = NX.el('label', 'macro-form-label');
            var span = NX.el('span', 'macro-form-label-text');
            span.textContent = labelText;
            var input = NX.el('input', 'crud-input macro-form-input');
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

        var activeLabel = NX.el('label', 'macro-form-toggle');
        var activeCheck = NX.el('input');
        activeCheck.type = 'checkbox';
        activeCheck.dataset.field = 'active';
        activeCheck.checked = isEdit ? (rule.active !== false) : true;
        var activeText = NX.el('span', 'macro-form-toggle-text');
        activeText.textContent = 'Активно';
        activeLabel.appendChild(activeCheck);
        activeLabel.appendChild(activeText);
        form.appendChild(activeLabel);

        var errorEl = NX.el('div', 'macro-form-error');
        errorEl.style.display = 'none';
        form.appendChild(errorEl);

        var btnRow = NX.el('div', 'crud-form-actions');
        var cancelBtn = NX.el('button', 'crud-btn-cancel');
        cancelBtn.textContent = 'Отмена';
        cancelBtn.addEventListener('click', function() { _reloadHabitRules(container); });

        var submitBtn = NX.el('button', 'crud-btn-submit');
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
                    await NexusAPI.patch('/api/habits/rules/' + rule.id, { name: name, pattern: pattern, topic: topic, active: active });
                } else {
                    await NexusAPI.post('/api/habits/rules', { name: name, pattern: pattern, topic: topic, active: active });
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

    async function renderHome(container) {
        var home = NX.el('div', 'home-container');

        var weather = NX.el('div', 'home-weather');
        weather.innerHTML = '<span class="home-weather-icon">🌤</span><span class="home-weather-text">Узнать погоду</span>';
        weather.addEventListener('click', function() {
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction('Какая сейчас погода?'); }, 100);
        });
        home.appendChild(weather);

        var hour = new Date().getHours();
        var greetText = hour >= 5 && hour < 12 ? 'Доброе утро' :
                        hour >= 12 && hour < 18 ? 'Добрый день' :
                        hour >= 18 && hour < 23 ? 'Добрый вечер' : 'Доброй ночи';

        var greeting = NX.el('h1', 'home-greeting');
        greeting.textContent = greetText;
        home.appendChild(greeting);

        var subtitle = NX.el('p', 'home-subtitle');
        subtitle.textContent = 'Чем могу помочь?';
        home.appendChild(subtitle);

        var startBtn = NX.el('button', 'home-start-btn');
        startBtn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg> Начать чат';
        startBtn.addEventListener('click', function() { NexusApp.navigate('chat'); });
        home.appendChild(startBtn);

        var quickActions = NX.el('div', 'home-quick-actions');

        function addQuickAction(icon, label, onClick) {
            var btn = NX.el('button', 'home-action-btn');
            btn.innerHTML = '<span>' + icon + '</span><span>' + label + '</span>';
            btn.addEventListener('click', onClick);
            quickActions.appendChild(btn);
        }

        addQuickAction('📋', 'Логи', function() { NexusApp.navigate('logs'); });
        addQuickAction('⚠', 'Ошибки', function() {
            NexusApp.navigate('logs');
            setTimeout(function() {
                var level = document.getElementById('logs-level-filter');
                if (!level) return;
                level.value = 'ERROR';
                level.dispatchEvent(new Event('change'));
            }, 140);
        });
        home.appendChild(quickActions);

        var stats = NX.el('div', 'home-stats');
        stats.innerHTML =
            '<div class="home-stat-card"><div class="home-stat-value" id="home-stat-errors">-</div><div class="home-stat-label">Ошибки сегодня</div></div>' +
            '<div class="home-stat-card"><div class="home-stat-value" id="home-stat-total">-</div><div class="home-stat-label">Логов сегодня</div></div>' +
            '<div class="home-stat-card"><div class="home-stat-value" id="home-stat-sessions">-</div><div class="home-stat-label">Сессий</div></div>';
        home.appendChild(stats);

        try {
            var today = new Date().toISOString().slice(0, 10);
            var result = await Promise.all([
                NexusAPI.get('/api/sessions').catch(function() { return { sessions: [] }; }),
                NexusAPI.get('/api/logs/recent/errors?n=999').catch(function() { return { total: 0 }; }),
                NexusAPI.get('/api/logs/' + today).catch(function() { return { total: 0 }; }),
            ]);

            var sessData = result[0] || { sessions: [] };
            var errData = result[1] || { total: 0 };
            var logsData = result[2] || { total: 0 };

            var statErrors = document.getElementById('home-stat-errors');
            var statTotal = document.getElementById('home-stat-total');
            var statSessions = document.getElementById('home-stat-sessions');
            if (statErrors) {
                statErrors.textContent = String(errData.total || 0);
                if ((errData.total || 0) > 0) statErrors.style.color = 'var(--red)';
            }
            if (statTotal) statTotal.textContent = String(logsData.total || 0);
            if (statSessions) statSessions.textContent = String((sessData.sessions || []).length);

            var sessions = (sessData.sessions || []).slice(0, 3);
            if (sessions.length > 0) {
                var titleEl = NX.el('div', 'home-sessions-title');
                titleEl.textContent = 'Недавние сессии';
                home.appendChild(titleEl);

                var grid = NX.el('div', 'home-sessions-grid');
                sessions.forEach(function(s) {
                    var card = NX.el('div', 'home-session-card');
                    card.addEventListener('click', function() { NexusApp.navigate('chat'); });
                    var name = NX.el('div', 'home-session-name');
                    name.textContent = s.name || 'Новый чат';
                    var meta = NX.el('div', 'home-session-meta');
                    meta.textContent = timeAgo(s.last_active || s.created_at);
                    var count = NX.el('div', 'home-session-count');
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
            var highlightEl = cpuFill.closest && cpuFill.closest('.card');
            if (highlightEl) {
                highlightEl.style.transition = 'box-shadow 0.3s ease';
                highlightEl.style.boxShadow = '0 0 0 2px rgba(0,229,200,0.5)';
                setTimeout(function() { highlightEl.style.boxShadow = ''; }, 1500);
            }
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
                var row = NX.el('div');
                row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--border)';
                var info = NX.el('div');
                var name = NX.el('strong');
                name.textContent = h.name;
                var evt = NX.el('span');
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
                var row = NX.el('div');
                row.style.cssText = 'padding:8px 0;border-bottom:1px solid var(--border)';
                var name = NX.el('strong');
                name.textContent = p.name;
                var desc = NX.el('div');
                desc.style.cssText = 'color:var(--text-dim);font-size:0.9em;margin-top:2px';
                desc.textContent = p.description + ' (' + p.stages + ' этапа)';
                row.appendChild(name);
                row.appendChild(desc);
                c.body.appendChild(row);
            });
        } catch(e) { c.body.textContent = 'Ошибка загрузки пайплайнов'; }
    }

    function _addCardDesc(header, text) {
        var h3 = header.querySelector('h3');
        var group = NX.el('div', 'card-title-group');
        header.insertBefore(group, h3);
        group.appendChild(h3);
        var desc = NX.el('div', 'card-desc text-muted');
        desc.textContent = text;
        group.appendChild(desc);
    }

    return { renderHome: renderHome, renderStatus: renderStatus, renderNotes: renderNotes, renderMemory: renderMemory, renderApps: renderApps, renderTools: renderTools, handleDashboardUpdate: handleDashboardUpdate, renderHooks: renderHooks, renderPipelines: renderPipelines };
})();
