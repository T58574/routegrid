window.NexusPrompts = (function() {

    async function render(container) {
        container.innerHTML = '<h2 class="section-title">✨ Промпты</h2>' +
            '<div class="prompts-toolbar"><button class="btn-add-prompt" id="add-prompt-btn">+ Добавить</button></div>' +
            '<div class="prompts-grid" id="prompts-grid"></div>';

        container.querySelector('#add-prompt-btn').addEventListener('click', _showNewPromptForm);
        await _loadPrompts(container.querySelector('#prompts-grid'));
    }

    async function _loadPrompts(grid) {
        grid.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
        try {
            const data = await NexusAPI.get('/api/prompts');
            grid.innerHTML = '';
            if (!data.prompts || data.prompts.length === 0) {
                grid.innerHTML = '<div class="text-muted" style="padding:12px 0">Промптов нет. Нажми "+ Добавить".</div>';
                return;
            }
            data.prompts.forEach(function(p) { grid.appendChild(_buildCard(p)); });
        } catch(e) {
            grid.innerHTML = '<div class="error-msg">Ошибка загрузки промптов</div>';
        }
    }

    function _buildCard(p) {
        const card = document.createElement('div');
        card.className = 'prompt-card' + (p.active ? '' : ' prompt-inactive');
        card.dataset.id = p.id;

        const header = document.createElement('div');
        header.className = 'prompt-card-header';

        const nameEl = document.createElement('div');
        nameEl.className = 'prompt-name';
        nameEl.textContent = p.name;

        const roleEl = document.createElement('span');
        roleEl.className = 'prompt-role-badge';
        roleEl.textContent = p.role;

        const actions = document.createElement('div');
        actions.className = 'prompt-actions';

        // Toggle
        const toggle = _createToggle(p.active, function(enabled) {
            NexusAPI.patch('/api/prompts/' + p.id, { active: enabled }).catch(console.error);
            card.classList.toggle('prompt-inactive', !enabled);
        });

        // Improve button
        const improveBtn = document.createElement('button');
        improveBtn.className = 'prompt-improve-btn';
        improveBtn.title = 'Улучшить с Нексусом';
        improveBtn.innerHTML = '✨';
        improveBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            _improveWithNexus(p, card);
        });

        // Delete button
        const delBtn = document.createElement('button');
        delBtn.className = 'prompt-delete-btn';
        delBtn.title = 'Удалить';
        delBtn.innerHTML = '&times;';
        delBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            if (!confirm('Удалить промпт "' + p.name + '"?')) return;
            NexusAPI.delete('/api/prompts/' + p.id).then(function() {
                card.remove();
            }).catch(function() { alert('Ошибка удаления'); });
        });

        actions.appendChild(toggle);
        actions.appendChild(improveBtn);
        actions.appendChild(delBtn);
        header.appendChild(nameEl);
        header.appendChild(roleEl);
        header.appendChild(actions);
        card.appendChild(header);

        // Preview text
        const preview = document.createElement('div');
        preview.className = 'prompt-preview';
        preview.textContent = (p.content || '').slice(0, 100) + ((p.content || '').length > 100 ? '…' : '');
        card.appendChild(preview);

        // Inline editor (hidden by default)
        const editor = document.createElement('div');
        editor.className = 'prompt-editor hidden';

        const nameInput = document.createElement('input');
        nameInput.className = 'prompt-edit-name';
        nameInput.value = p.name;
        nameInput.placeholder = 'Название';

        const roleSelect = document.createElement('select');
        roleSelect.className = 'prompt-edit-role';
        ['system', 'user', 'assistant'].forEach(function(r) {
            const opt = document.createElement('option');
            opt.value = r;
            opt.textContent = r;
            if (r === p.role) opt.selected = true;
            roleSelect.appendChild(opt);
        });

        const textarea = document.createElement('textarea');
        textarea.className = 'prompt-edit-textarea';
        textarea.value = p.content || '';
        textarea.rows = 6;
        textarea.placeholder = 'Текст промпта...';

        editor.appendChild(nameInput);
        editor.appendChild(roleSelect);
        editor.appendChild(textarea);
        card.appendChild(editor);

        // Attach copilot to prompt textarea
        if (window.NexusCopilot) {
            NexusCopilot.attach(textarea, 'prompt');
        }

        // Click to expand/collapse editor
        card.addEventListener('click', function(e) {
            if (e.target.closest('.prompt-actions') || e.target.closest('.prompt-editor')) return;
            const isOpen = !editor.classList.contains('hidden');
            if (isOpen) {
                editor.classList.add('hidden');
                preview.classList.remove('hidden');
            } else {
                editor.classList.remove('hidden');
                preview.classList.add('hidden');
                textarea.focus();
            }
        });

        // Auto-save on blur/change
        var _saveTimeout = null;
        function _scheduleSave() {
            clearTimeout(_saveTimeout);
            _saveTimeout = setTimeout(function() {
                const newName = nameInput.value.trim();
                const newContent = textarea.value;
                const newRole = roleSelect.value;
                if (!newName) return;
                NexusAPI.patch('/api/prompts/' + p.id, {
                    name: newName,
                    content: newContent,
                    role: newRole,
                }).then(function() {
                    p.name = newName;
                    p.content = newContent;
                    p.role = newRole;
                    nameEl.textContent = newName;
                    roleEl.textContent = newRole;
                    preview.textContent = newContent.slice(0, 100) + (newContent.length > 100 ? '…' : '');
                }).catch(console.error);
            }, 800);
        }

        textarea.addEventListener('input', _scheduleSave);
        nameInput.addEventListener('input', _scheduleSave);
        roleSelect.addEventListener('change', _scheduleSave);

        return card;
    }

    function _createToggle(enabled, onChange) {
        const label = document.createElement('label');
        label.className = 'toggle';
        label.title = enabled ? 'Активен' : 'Выключен';
        label.addEventListener('click', function(e) { e.stopPropagation(); });
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = enabled;
        input.addEventListener('change', function() {
            label.title = this.checked ? 'Активен' : 'Выключен';
            onChange(this.checked);
        });
        const slider = document.createElement('span');
        slider.className = 'toggle-slider';
        label.appendChild(input);
        label.appendChild(slider);
        return label;
    }

    function _showNewPromptForm() {
        const grid = document.getElementById('prompts-grid');
        if (document.getElementById('new-prompt-card')) return;

        const card = document.createElement('div');
        card.className = 'prompt-card new-prompt-card';
        card.id = 'new-prompt-card';
        card.innerHTML =
            '<div class="prompt-editor" style="display:block">' +
            '<input class="prompt-edit-name" id="new-prompt-name" placeholder="Название промпта" />' +
            '<select class="prompt-edit-role" id="new-prompt-role">' +
            '<option value="system">system</option>' +
            '<option value="user">user</option>' +
            '<option value="assistant">assistant</option>' +
            '</select>' +
            '<textarea class="prompt-edit-textarea" id="new-prompt-content" rows="5" placeholder="Текст промпта..."></textarea>' +
            '<div class="new-prompt-btns">' +
            '<button class="btn-save-prompt" id="save-new-prompt-btn">Сохранить</button>' +
            '<button class="btn-cancel-prompt" id="cancel-new-prompt-btn">Отмена</button>' +
            '</div></div>';

        grid.prepend(card);

        // Attach copilot to new prompt textarea
        if (window.NexusCopilot) {
            var newTextarea = card.querySelector('#new-prompt-content');
            if (newTextarea) NexusCopilot.attach(newTextarea, 'prompt');
        }

        card.querySelector('#new-prompt-name').focus();

        card.querySelector('#cancel-new-prompt-btn').addEventListener('click', function() { card.remove(); });
        card.querySelector('#save-new-prompt-btn').addEventListener('click', async function() {
            const name = card.querySelector('#new-prompt-name').value.trim();
            const content = card.querySelector('#new-prompt-content').value;
            const role = card.querySelector('#new-prompt-role').value;
            if (!name) { card.querySelector('#new-prompt-name').focus(); return; }
            try {
                await NexusAPI.post('/api/prompts', { name, content, role });
                card.remove();
                await _loadPrompts(document.getElementById('prompts-grid'));
            } catch(e) {
                alert('Ошибка сохранения');
            }
        });
    }

    function _improveWithNexus(p, card) {
        // Open editor if hidden
        var editor = card.querySelector('.prompt-editor');
        var preview = card.querySelector('.prompt-preview');
        if (editor && editor.classList.contains('hidden')) {
            editor.classList.remove('hidden');
            if (preview) preview.classList.add('hidden');
        }
        // Use copilot to improve inline
        var textarea = card.querySelector('.prompt-edit-textarea');
        if (textarea && textarea._copilot && window.NexusCopilot) {
            textarea.focus();
            NexusCopilot.run(textarea, 'clearer');
        } else {
            NexusApp.navigate('chat');
            setTimeout(function() {
                var msg = 'Улучши этот промпт (role: ' + p.role + '). Сделай его более чётким, конкретным и эффективным. Верни только текст улучшенного промпта без пояснений.\n\n---\n' + p.content;
                NexusChat.sendQuickAction(msg);
            }, 100);
        }
    }

    return { render };
})();
