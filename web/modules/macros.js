/**
 * @module macros | Macro manager with drag-and-drop action steps, CRUD, and execute
 * @screen hub (Инструменты)
 * @api GET /api/macros, POST /api/macros, PATCH /api/macros/{id}, DELETE /api/macros/{id}, POST /api/macros/{id}/execute
 * @deps nx-utils, nx-api
 */
window.NexusMacros = (function() {

    var _dragSrcIndex = null;

    var ACTION_TYPES = [
        { value: 'open_url', label: 'Открыть URL' },
        { value: 'send_message', label: 'Отправить сообщение' },
        { value: 'launch_app', label: 'Запустить приложение' },
        { value: 'notify', label: 'Уведомление' }
    ];

    function _createActionRow(action, index) {
        var row = document.createElement('div');
        row.className = 'macro-action-row';
        row.draggable = true;
        row.dataset.index = index;

        var handle = NX.el('span', 'macro-action-handle');
        handle.textContent = '⠿';

        var typeSelect = document.createElement('select');
        typeSelect.className = 'crud-input macro-action-type';
        ACTION_TYPES.forEach(function(opt) {
            var option = document.createElement('option');
            option.value = opt.value;
            option.textContent = opt.label;
            typeSelect.appendChild(option);
        });
        if (action && action.type) typeSelect.value = action.type;

        var paramWrap = NX.el('div', 'macro-action-param');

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
        }

        _buildParamInput(typeSelect.value, action ? action.param : '');
        typeSelect.addEventListener('change', function() { _buildParamInput(typeSelect.value, ''); });

        var delBtn = NX.el('button', 'macro-action-del');
        delBtn.textContent = '×';
        delBtn.title = 'Удалить шаг';
        delBtn.addEventListener('click', function() { row.parentNode.removeChild(row); });

        row.addEventListener('dragstart', function(e) {
            var rows = Array.from(row.parentNode.querySelectorAll('.macro-action-row'));
            _dragSrcIndex = rows.indexOf(row);
            e.dataTransfer.effectAllowed = 'move';
        });
        row.addEventListener('dragover', function(e) {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'move';
        });
        row.addEventListener('drop', function(e) {
            e.preventDefault();
            var rows = Array.from(row.parentNode.querySelectorAll('.macro-action-row'));
            var targetIndex = rows.indexOf(row);
            if (_dragSrcIndex === null || _dragSrcIndex === targetIndex) return;
            var src = rows[_dragSrcIndex];
            if (_dragSrcIndex < targetIndex) {
                row.parentNode.insertBefore(src, row.nextSibling);
            } else {
                row.parentNode.insertBefore(src, row);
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
        var actions = [];
        form.querySelectorAll('.macro-action-row').forEach(function(row) {
            var type = row.querySelector('select').value;
            var paramEl = row.querySelector('[data-param]');
            var param = paramEl ? paramEl.value.trim() : '';
            if (type) actions.push({ type: type, param: param });
        });
        return {
            name: form.querySelector('[data-field="name"]').value.trim(),
            trigger_phrase: (form.querySelector('[data-field="trigger_phrase"]') || {}).value
                ? form.querySelector('[data-field="trigger_phrase"]').value.trim() : '',
            active: form.querySelector('[data-field="active"]') ? form.querySelector('[data-field="active"]').checked : true,
            actions: actions
        };
    }

    function _renderEditor(container, macro) {
        var isEdit = !!macro;
        var wrap = NX.el('div', 'macro-editor-wrap');

        var heading = NX.el('h2', 'section-title');
        heading.textContent = isEdit ? 'Редактировать макрос' : 'Новый макрос';
        wrap.appendChild(heading);

        var form = NX.el('div', 'crud-form');

        function _field(labelText, inputEl) {
            var label = NX.el('label', 'macro-form-label');
            var span = NX.el('span', 'macro-form-label-text');
            span.textContent = labelText;
            label.appendChild(span);
            label.appendChild(inputEl);
            return label;
        }

        var nameInput = document.createElement('input');
        nameInput.className = 'crud-input macro-form-input';
        nameInput.placeholder = 'Мой макрос';
        nameInput.dataset.field = 'name';
        if (isEdit) nameInput.value = macro.name || '';
        form.appendChild(_field('Название *', nameInput));

        var triggerInput = document.createElement('input');
        triggerInput.className = 'crud-input macro-form-input';
        triggerInput.placeholder = 'например: рабочее утро';
        triggerInput.dataset.field = 'trigger_phrase';
        if (isEdit) triggerInput.value = macro.trigger_phrase || '';
        form.appendChild(_field('Фраза-триггер (необязательно)', triggerInput));

        var activeLabel = NX.el('label', 'macro-form-toggle');
        var activeCheck = document.createElement('input');
        activeCheck.type = 'checkbox';
        activeCheck.dataset.field = 'active';
        activeCheck.checked = isEdit ? (macro.active !== false) : true;
        var activeLabelText = NX.el('span', 'macro-form-toggle-text');
        activeLabelText.textContent = 'Активен';
        activeLabel.appendChild(activeCheck);
        activeLabel.appendChild(activeLabelText);
        form.appendChild(activeLabel);

        var actionsTitle = NX.el('div', 'macro-form-label-text');
        actionsTitle.textContent = 'Шаги';
        form.appendChild(actionsTitle);

        var actionsList = NX.el('div', 'item-list macro-actions-list');
        var initActions = isEdit && macro.actions && macro.actions.length ? macro.actions : [];
        initActions.forEach(function(act, i) { actionsList.appendChild(_createActionRow(act, i)); });
        form.appendChild(actionsList);

        var addActionBtn = NX.el('button', 'crud-add-btn macro-add-action-btn');
        addActionBtn.textContent = '+ Добавить шаг';
        addActionBtn.addEventListener('click', function() {
            actionsList.appendChild(_createActionRow(null, actionsList.querySelectorAll('.macro-action-row').length));
        });
        form.appendChild(addActionBtn);

        var errorEl = NX.el('div', 'macro-form-error');
        errorEl.style.display = 'none';
        form.appendChild(errorEl);

        var btnRow = NX.el('div', 'crud-form-actions');

        var cancelBtn = NX.el('button', 'crud-btn-cancel');
        cancelBtn.textContent = 'Отмена';
        cancelBtn.addEventListener('click', function() { _reload(container); });

        var submitBtn = NX.el('button', 'crud-btn-submit');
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
            } catch (e) {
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

        var headerRow = NX.el('div', 'macros-toolbar');
        var title = NX.el('h2', 'section-title');
        title.style.margin = '0';
        title.textContent = 'Макросы';
        headerRow.appendChild(title);

        var addBtn = NX.el('button', 'crud-add-btn');
        addBtn.textContent = '+ Новый макрос';
        addBtn.addEventListener('click', function() { _renderEditor(container, null); });
        headerRow.appendChild(addBtn);
        container.appendChild(headerRow);

        if (!macros || !macros.length) {
            var empty = NX.el('div', 'macro-empty');
            empty.textContent = 'Нет макросов. Создайте первый!';
            container.appendChild(empty);
            return;
        }

        var grid = NX.el('div', 'cards-grid');

        macros.forEach(function(macro) {
            var card = NX.el('div', 'card');
            var cardHeader = NX.el('div', 'card-header');

            var nameEl = document.createElement('h3');
            nameEl.textContent = macro.name;
            cardHeader.appendChild(nameEl);

            var headerRight = NX.el('div', 'macro-card-actions');

            var activeWrap = NX.el('label', 'macro-card-toggle');
            var activeCheck = document.createElement('input');
            activeCheck.type = 'checkbox';
            activeCheck.checked = macro.active !== false;
            activeCheck.addEventListener('change', function() {
                NexusAPI.patch('/api/macros/' + macro.id, { active: activeCheck.checked }).catch(function(e) {
                    console.error('Toggle failed:', e);
                    activeCheck.checked = !activeCheck.checked;
                });
            });
            var activeText = NX.el('span', 'text-muted');
            activeText.style.fontSize = '0.78rem';
            activeText.textContent = 'вкл';
            activeWrap.appendChild(activeCheck);
            activeWrap.appendChild(activeText);
            headerRight.appendChild(activeWrap);

            var editBtn = NX.el('button', 'macro-edit-btn');
            editBtn.title = 'Редактировать';
            editBtn.textContent = '✏';
            editBtn.addEventListener('click', function() { _renderEditor(container, macro); });
            headerRight.appendChild(editBtn);

            var delBtn = NX.el('button', 'crud-del-btn');
            delBtn.title = 'Удалить';
            delBtn.textContent = '×';
            delBtn.addEventListener('click', async function() {
                if (!confirm('Удалить макрос "' + macro.name + '"?')) return;
                try {
                    await NexusAPI.httpDelete('/api/macros/' + macro.id);
                    _reload(container);
                } catch (e) {
                    alert('Ошибка удаления: ' + (e.message || String(e)));
                }
            });
            headerRight.appendChild(delBtn);

            cardHeader.appendChild(headerRight);
            card.appendChild(cardHeader);

            var cardBody = NX.el('div', 'card-body');

            if (macro.trigger_phrase) {
                var triggerWrap = NX.el('div', 'macro-trigger-wrap');
                var triggerBadge = NX.badge(macro.trigger_phrase);
                triggerWrap.appendChild(triggerBadge);
                cardBody.appendChild(triggerWrap);
            }

            if (macro.actions && macro.actions.length) {
                var stepsEl = NX.el('div', 'macro-steps-preview');
                stepsEl.textContent = macro.actions.length + ' шаг' +
                    (macro.actions.length === 1 ? '' : macro.actions.length < 5 ? 'а' : 'ов');
                cardBody.appendChild(stepsEl);
            }

            var execBtn = NX.el('button', 'macro-run-btn macro-card-exec');
            execBtn.textContent = '▶ Запустить';
            execBtn.addEventListener('click', async function() {
                execBtn.disabled = true;
                execBtn.textContent = 'Выполняется...';
                try {
                    await NexusAPI.post('/api/macros/' + macro.id + '/execute');
                    execBtn.textContent = '✓ Выполнено';
                } catch (e) {
                    execBtn.textContent = 'Ошибка';
                }
                setTimeout(function() {
                    execBtn.disabled = false;
                    execBtn.textContent = '▶ Запустить';
                }, 2000);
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
        } catch (e) {
            container.innerHTML = NX.error('Ошибка загрузки: ' + (e.message || String(e)));
        }
    }

    async function render(container) {
        container.innerHTML = NX.loading();
        await _reload(container);
    }

    return { render: render };
})();
