window.NexusMacros = (function() {

    var _dragSrcIndex = null;

    function _createActionRow(action, index) {
        var row = document.createElement('div');
        row.className = 'macro-action-row';
        row.draggable = true;
        row.dataset.index = index;

        var handle = document.createElement('span');
        handle.textContent = '⠿';
        handle.className = 'macro-action-handle';

        var typeSelect = document.createElement('select');
        typeSelect.className = 'crud-input macro-action-type';
        var typeOptions = [
            { value: 'open_url', label: 'Открыть URL' },
            { value: 'send_message', label: 'Отправить сообщение' },
            { value: 'launch_app', label: 'Запустить приложение' },
            { value: 'notify', label: 'Уведомление' }
        ];
        typeOptions.forEach(function(opt) {
            var option = document.createElement('option');
            option.value = opt.value;
            option.textContent = opt.label;
            typeSelect.appendChild(option);
        });
        if (action && action.type) typeSelect.value = action.type;

        var paramWrap = document.createElement('div');
        paramWrap.className = 'macro-action-param';

        function _buildParamInput(type, currentVal) {
            paramWrap.innerHTML = '';
            var el;
            if (type === 'send_message' || type === 'notify') {
                el = document.createElement('textarea');
                el.className = 'crud-input macro-action-textarea';
                el.rows = 2;
                el.placeholder = type === 'notify' ? 'Текст уведомления' : 'Текст сообщения';
            } else {
                el = document.createElement('input');
                el.className = 'crud-input macro-action-input';
                el.placeholder = type === 'open_url' ? 'https://...' : 'Имя приложения';
            }
            el.dataset.param = '1';
            if (currentVal) el.value = currentVal;
            paramWrap.appendChild(el);
            return el;
        }

        _buildParamInput(typeSelect.value, action ? action.param : '');

        typeSelect.addEventListener('change', function() {
            _buildParamInput(typeSelect.value, '');
        });

        var delBtn = document.createElement('button');
        delBtn.textContent = '×';
        delBtn.className = 'macro-action-del';
        delBtn.title = 'Удалить шаг';
        delBtn.addEventListener('click', function() {
            row.parentNode.removeChild(row);
        });

        row.addEventListener('dragstart', function(e) {
            var list = row.parentNode;
            var rows = Array.from(list.querySelectorAll('.macro-action-row'));
            _dragSrcIndex = rows.indexOf(row);
            e.dataTransfer.effectAllowed = 'move';
        });

        row.addEventListener('dragover', function(e) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
        });

        row.addEventListener('drop', function(e) {
            e.preventDefault();
            var list = row.parentNode;
            var rows = Array.from(list.querySelectorAll('.macro-action-row'));
            var targetIndex = rows.indexOf(row);
            if (_dragSrcIndex === null || _dragSrcIndex === targetIndex) return;
            var src = rows[_dragSrcIndex];
            if (_dragSrcIndex < targetIndex) {
                list.insertBefore(src, row.nextSibling);
            } else {
                list.insertBefore(src, row);
            }
            _dragSrcIndex = null;
        });

        row.appendChild(handle);
        row.appendChild(typeSelect);
        row.appendChild(paramWrap);
        row.appendChild(delBtn);
        return row;
    }

    function _collectFormData(form) {
        var nameInput = form.querySelector('[data-field="name"]');
        var triggerInput = form.querySelector('[data-field="trigger_phrase"]');
        var activeCheck = form.querySelector('[data-field="active"]');
        var actionRows = form.querySelectorAll('.macro-action-row');

        var actions = [];
        actionRows.forEach(function(row) {
            var type = row.querySelector('select').value;
            var paramEl = row.querySelector('[data-param]');
            var param = paramEl ? paramEl.value.trim() : '';
            if (type) actions.push({ type: type, param: param });
        });

        return {
            name: nameInput.value.trim(),
            trigger_phrase: triggerInput ? triggerInput.value.trim() : '',
            active: activeCheck ? activeCheck.checked : true,
            actions: actions
        };
    }

    function _renderEditor(container, macro) {
        var isEdit = !!macro;
        var wrap = document.createElement('div');
        wrap.className = 'macro-editor-wrap';

        var heading = document.createElement('h2');
        heading.className = 'section-title';
        heading.textContent = isEdit ? 'Редактировать макрос' : 'Новый макрос';
        wrap.appendChild(heading);

        var form = document.createElement('div');
        form.className = 'crud-form';

        // Name
        var nameLabel = document.createElement('label');
        nameLabel.className = 'macro-form-label';
        var nameLabelText = document.createElement('span');
        nameLabelText.className = 'macro-form-label-text';
        nameLabelText.textContent = 'Название *';
        var nameInput = document.createElement('input');
        nameInput.className = 'crud-input macro-form-input';
        nameInput.placeholder = 'Мой макрос';
        nameInput.dataset.field = 'name';
        if (isEdit) nameInput.value = macro.name || '';
        nameLabel.appendChild(nameLabelText);
        nameLabel.appendChild(nameInput);
        form.appendChild(nameLabel);

        // Trigger phrase
        var triggerLabel = document.createElement('label');
        triggerLabel.className = 'macro-form-label';
        var triggerLabelText = document.createElement('span');
        triggerLabelText.className = 'macro-form-label-text';
        triggerLabelText.textContent = 'Фраза-триггер (необязательно)';
        var triggerInput = document.createElement('input');
        triggerInput.className = 'crud-input macro-form-input';
        triggerInput.placeholder = 'например: рабочее утро';
        triggerInput.dataset.field = 'trigger_phrase';
        if (isEdit) triggerInput.value = macro.trigger_phrase || '';
        triggerLabel.appendChild(triggerLabelText);
        triggerLabel.appendChild(triggerInput);
        form.appendChild(triggerLabel);

        // Active toggle
        var activeLabel = document.createElement('label');
        activeLabel.className = 'macro-form-toggle';
        var activeCheck = document.createElement('input');
        activeCheck.type = 'checkbox';
        activeCheck.dataset.field = 'active';
        activeCheck.checked = isEdit ? (macro.active !== false) : true;
        var activeLabelText = document.createElement('span');
        activeLabelText.className = 'macro-form-toggle-text';
        activeLabelText.textContent = 'Активен';
        activeLabel.appendChild(activeCheck);
        activeLabel.appendChild(activeLabelText);
        form.appendChild(activeLabel);

        // Actions section
        var actionsTitle = document.createElement('div');
        actionsTitle.className = 'macro-form-label-text';
        actionsTitle.textContent = 'Шаги';
        form.appendChild(actionsTitle);

        var actionsList = document.createElement('div');
        actionsList.className = 'item-list';
        actionsList.classList.add('macro-actions-list');

        var initActions = isEdit && macro.actions && macro.actions.length ? macro.actions : [];
        initActions.forEach(function(act, i) {
            actionsList.appendChild(_createActionRow(act, i));
        });
        form.appendChild(actionsList);

        var addActionBtn = document.createElement('button');
        addActionBtn.className = 'crud-add-btn';
        addActionBtn.textContent = '+ Добавить шаг';
        addActionBtn.classList.add('macro-add-action-btn');
        addActionBtn.addEventListener('click', function() {
            var rows = actionsList.querySelectorAll('.macro-action-row');
            actionsList.appendChild(_createActionRow(null, rows.length));
        });
        form.appendChild(addActionBtn);

        // Error display
        var errorEl = document.createElement('div');
        errorEl.className = 'macro-form-error';
        errorEl.style.display = 'none';
        form.appendChild(errorEl);

        // Buttons
        var btnRow = document.createElement('div');
        btnRow.className = 'crud-form-actions';

        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'crud-btn-cancel';
        cancelBtn.textContent = 'Отмена';
        cancelBtn.addEventListener('click', function() {
            _reload(container);
        });

        var submitBtn = document.createElement('button');
        submitBtn.className = 'crud-btn-submit';
        submitBtn.textContent = isEdit ? 'Сохранить' : 'Создать';

        submitBtn.addEventListener('click', async function() {
            var data = _collectFormData(form);
            if (!data.name) {
                errorEl.textContent = 'Введите название макроса.';
                errorEl.style.display = '';
                return;
            }
            errorEl.style.display = 'none';
            submitBtn.disabled = true;
            submitBtn.textContent = isEdit ? 'Сохраняю...' : 'Создаю...';
            try {
                if (isEdit) {
                    await NexusAPI.patch('/api/macros/' + macro.id, data);
                } else {
                    await NexusAPI.post('/api/macros', data);
                }
                _reload(container);
            } catch(e) {
                errorEl.textContent = 'Ошибка: ' + (e.message || String(e));
                errorEl.style.display = '';
                submitBtn.disabled = false;
                submitBtn.textContent = isEdit ? 'Сохранить' : 'Создать';
            }
        });

        btnRow.appendChild(cancelBtn);
        btnRow.appendChild(submitBtn);
        form.appendChild(btnRow);
        wrap.appendChild(form);

        container.innerHTML = '';
        container.appendChild(wrap);
    }

    function _renderList(container, macros) {
        container.innerHTML = '';

        var headerRow = document.createElement('div');
        headerRow.className = 'macros-toolbar';

        var title = document.createElement('h2');
        title.className = 'section-title';
        title.style.margin = '0';
        title.textContent = 'Макросы';
        headerRow.appendChild(title);

        var addBtn = document.createElement('button');
        addBtn.className = 'crud-add-btn';
        addBtn.textContent = '+ Новый макрос';
        addBtn.addEventListener('click', function() {
            _renderEditor(container, null);
        });
        headerRow.appendChild(addBtn);
        container.appendChild(headerRow);

        if (!macros || !macros.length) {
            var empty = document.createElement('div');
            empty.className = 'macro-empty';
            empty.textContent = 'Нет макросов. Создайте первый!';
            container.appendChild(empty);
            return;
        }

        var grid = document.createElement('div');
        grid.className = 'cards-grid';

        macros.forEach(function(macro) {
            var card = document.createElement('div');
            card.className = 'card';

            // Card header
            var cardHeader = document.createElement('div');
            cardHeader.className = 'card-header';

            var nameEl = document.createElement('h3');
            nameEl.textContent = macro.name;
            cardHeader.appendChild(nameEl);

            var headerRight = document.createElement('div');
            headerRight.className = 'macro-card-actions';

            // Active toggle
            var activeWrap = document.createElement('label');
            activeWrap.className = 'macro-card-toggle';
            var activeCheck = document.createElement('input');
            activeCheck.type = 'checkbox';
            activeCheck.checked = macro.active !== false;
            activeCheck.addEventListener('change', function() {
                NexusAPI.patch('/api/macros/' + macro.id, { active: activeCheck.checked }).catch(function(e) {
                    console.error('Toggle failed:', e);
                    activeCheck.checked = !activeCheck.checked;
                });
            });
            var activeText = document.createElement('span');
            activeText.className = 'text-muted';
            activeText.style.fontSize = '0.78rem';
            activeText.textContent = 'вкл';
            activeWrap.appendChild(activeCheck);
            activeWrap.appendChild(activeText);
            headerRight.appendChild(activeWrap);

            // Edit button
            var editBtn = document.createElement('button');
            editBtn.className = 'macro-edit-btn';
            editBtn.title = 'Редактировать';
            editBtn.textContent = '✏';
            editBtn.addEventListener('click', function() {
                _renderEditor(container, macro);
            });
            headerRight.appendChild(editBtn);

            // Delete button
            var delBtn = document.createElement('button');
            delBtn.className = 'crud-del-btn';
            delBtn.title = 'Удалить';
            delBtn.textContent = '×';
            delBtn.addEventListener('click', async function() {
                if (!confirm('Удалить макрос "' + macro.name + '"?')) return;
                try {
                    await NexusAPI.httpDelete('/api/macros/' + macro.id);
                    _reload(container);
                } catch(e) {
                    alert('Ошибка удаления: ' + (e.message || String(e)));
                }
            });
            headerRight.appendChild(delBtn);

            cardHeader.appendChild(headerRight);
            card.appendChild(cardHeader);

            // Card body
            var cardBody = document.createElement('div');
            cardBody.className = 'card-body';

            if (macro.trigger_phrase) {
                var triggerWrap = document.createElement('div');
                triggerWrap.className = 'macro-trigger-wrap';
                var triggerBadge = document.createElement('span');
                triggerBadge.className = 'badge';
                triggerBadge.textContent = macro.trigger_phrase;
                triggerWrap.appendChild(triggerBadge);
                cardBody.appendChild(triggerWrap);
            }

            if (macro.actions && macro.actions.length) {
                var stepsEl = document.createElement('div');
                stepsEl.className = 'macro-steps-preview';
                stepsEl.textContent = macro.actions.length + ' шаг' + (macro.actions.length === 1 ? '' : macro.actions.length < 5 ? 'а' : 'ов');
                cardBody.appendChild(stepsEl);
            }

            // Execute button
            var execBtn = document.createElement('button');
            execBtn.className = 'macro-run-btn macro-card-exec';
            execBtn.textContent = '▶ Запустить';
            execBtn.addEventListener('click', async function() {
                execBtn.disabled = true;
                execBtn.textContent = 'Выполняется...';
                try {
                    await NexusAPI.post('/api/macros/' + macro.id + '/execute');
                    execBtn.textContent = '✓ Выполнено';
                    setTimeout(function() {
                        execBtn.disabled = false;
                        execBtn.textContent = '▶ Запустить';
                    }, 2000);
                } catch(e) {
                    execBtn.textContent = 'Ошибка';
                    setTimeout(function() {
                        execBtn.disabled = false;
                        execBtn.textContent = '▶ Запустить';
                    }, 2000);
                }
            });
            cardBody.appendChild(execBtn);

            card.appendChild(cardBody);
            grid.appendChild(card);
        });

        container.appendChild(grid);
    }

    async function _reload(container) {
        try {
            var data = await NexusAPI.get('/api/macros');
            _renderList(container, data.macros || []);
        } catch(e) {
            container.innerHTML = '<div style="color:var(--red);padding:20px">Ошибка загрузки: ' + (e.message || String(e)) + '</div>';
        }
    }

    async function render(container) {
        container.innerHTML = '<div style="padding:20px;color:var(--text-muted)">Загрузка...</div>';
        await _reload(container);
    }

    return { render: render };
})();
