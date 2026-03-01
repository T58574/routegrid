window.NexusClaudeSettings = (function() {
    'use strict';

    var ALL_TOOLS = ['Read', 'Write', 'Edit', 'Bash', 'WebSearch', 'WebFetch', 'Glob', 'Grep'];
    var MODELS = [
        { id: '', label: 'Default' },
        { id: 'sonnet', label: 'Sonnet' },
        { id: 'opus', label: 'Opus' },
        { id: 'haiku', label: 'Haiku' }
    ];

    var _settings = null;
    var _saveTimer = null;

    function render(container) {
        container.innerHTML =
            '<h2 class="section-title">Claude Code</h2>' +
            '<div class="claude-cards" id="claude-cards">' +
            '<div style="text-align:center;padding:40px;color:var(--text-muted)">Загрузка...</div>' +
            '</div>';
        _load();
    }

    function _load() {
        NexusAPI.get('/api/claude/settings').then(function(data) {
            _settings = data;
            _renderAll();
        }).catch(function() {
            document.getElementById('claude-cards').innerHTML =
                '<div style="text-align:center;padding:40px;color:var(--red)">Не удалось загрузить настройки</div>';
        });
    }

    function _renderAll() {
        var wrap = document.getElementById('claude-cards');
        if (!wrap) return;
        wrap.innerHTML = '';

        _renderConnection(wrap);
        _renderModel(wrap);
        _renderPrompt(wrap);
        _renderTools(wrap);
        _renderTest(wrap);
    }

    // ── Connection ─────────────────────────────────────────────
    function _renderConnection(wrap) {
        var card = _card('Подключение');
        var on = _settings.connected;
        card.body.innerHTML =
            '<div class="claude-conn-row">' +
                '<span class="claude-conn-dot ' + (on ? 'on' : 'off') + '"></span>' +
                '<span class="claude-conn-label">' + (on ? 'Подключён' : 'Отключён') + '</span>' +
            '</div>';

        var btn = document.createElement('button');
        btn.className = 'crud-btn-submit';
        btn.textContent = 'Переподключить';
        btn.style.marginTop = '10px';
        btn.onclick = function() {
            btn.disabled = true;
            btn.textContent = '...';
            NexusAPI.post('/api/claude/reconnect').then(function() {
                _load();
            }).catch(function() {
                btn.disabled = false;
                btn.textContent = 'Переподключить';
            });
        };
        card.body.appendChild(btn);
        wrap.appendChild(card.el);
    }

    // ── Model ──────────────────────────────────────────────────
    function _renderModel(wrap) {
        var card = _card('Модель');
        var row = document.createElement('div');
        row.className = 'claude-model-row';

        MODELS.forEach(function(m) {
            var btn = document.createElement('button');
            btn.className = 'claude-model-btn';
            btn.textContent = m.label;
            if (_settings.model === m.id) btn.classList.add('active');
            btn.onclick = function() {
                row.querySelectorAll('.claude-model-btn').forEach(function(b) {
                    b.classList.remove('active');
                });
                btn.classList.add('active');
                _settings.model = m.id;
                // Clear custom input if selecting preset
                var customInput = card.body.querySelector('input');
                if (customInput && m.id !== '') customInput.value = '';
                _save({ model: m.id });
            };
            row.appendChild(btn);
        });
        card.body.appendChild(row);

        // Custom model input
        var customWrap = document.createElement('div');
        customWrap.className = 'claude-custom-model';
        var customInput = document.createElement('input');
        customInput.className = 'crud-input';
        customInput.placeholder = 'Или введите ID модели (claude-sonnet-4-6)';
        // Show custom value if it doesn't match presets
        var isPreset = MODELS.some(function(m) { return m.id === _settings.model; });
        if (!isPreset && _settings.model) customInput.value = _settings.model;
        customInput.onchange = function() {
            var val = customInput.value.trim();
            if (val) {
                row.querySelectorAll('.claude-model-btn').forEach(function(b) {
                    b.classList.remove('active');
                });
                _settings.model = val;
                _save({ model: val });
            }
        };
        customWrap.appendChild(customInput);
        card.body.appendChild(customWrap);
        wrap.appendChild(card.el);
    }

    // ── System Prompt ──────────────────────────────────────────
    function _renderPrompt(wrap) {
        var card = _card('Системный промпт');
        var area = document.createElement('textarea');
        area.className = 'crud-input claude-prompt-area';
        area.placeholder = 'Пустое = промпт по умолчанию';
        area.value = _settings.system_prompt || '';
        area.oninput = function() {
            // Debounced save
            if (_saveTimer) clearTimeout(_saveTimer);
            _saveTimer = setTimeout(function() {
                _save({ system_prompt: area.value });
            }, 800);
        };
        card.body.appendChild(area);

        var hint = document.createElement('div');
        hint.style.cssText = 'font-size:0.75rem;color:var(--text-muted);margin-top:6px';
        hint.textContent = 'Оставьте пустым для промпта по умолчанию. Изменения применяются при следующем сообщении.';
        card.body.appendChild(hint);
        wrap.appendChild(card.el);
    }

    // ── Allowed Tools ──────────────────────────────────────────
    function _renderTools(wrap) {
        var card = _card('Разрешённые инструменты');
        var grid = document.createElement('div');
        grid.className = 'claude-tools-grid';

        var current = _settings.allowed_tools || ALL_TOOLS;

        ALL_TOOLS.forEach(function(tool) {
            var item = document.createElement('div');
            item.className = 'claude-tool-item';

            var cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.id = 'tool-' + tool;
            cb.checked = current.indexOf(tool) >= 0;
            cb.onchange = function() {
                var tools = [];
                grid.querySelectorAll('input[type="checkbox"]').forEach(function(c) {
                    if (c.checked) tools.push(c.id.replace('tool-', ''));
                });
                _settings.allowed_tools = tools;
                _save({ allowed_tools: tools });
            };

            var label = document.createElement('label');
            label.htmlFor = 'tool-' + tool;
            label.textContent = tool;

            item.appendChild(cb);
            item.appendChild(label);
            grid.appendChild(item);
        });

        card.body.appendChild(grid);
        wrap.appendChild(card.el);
    }

    // ── Test ───────────────────────────────────────────────────
    function _renderTest(wrap) {
        var card = _card('Тест подключения');
        var btn = document.createElement('button');
        btn.className = 'crud-btn-submit';
        btn.textContent = 'Тестировать';

        var resultEl = document.createElement('div');

        btn.onclick = function() {
            btn.disabled = true;
            btn.textContent = 'Тестирую...';
            resultEl.className = '';
            resultEl.textContent = '';

            NexusAPI.post('/api/claude/test').then(function(data) {
                btn.disabled = false;
                btn.textContent = 'Тестировать';
                resultEl.className = 'claude-test-result ' + (data.ok ? 'ok' : 'fail');
                if (data.ok) {
                    resultEl.textContent = 'OK — ' + data.latency_ms + 'ms';
                } else {
                    resultEl.textContent = 'Ошибка: ' + (data.error || 'unknown');
                }
            }).catch(function(err) {
                btn.disabled = false;
                btn.textContent = 'Тестировать';
                resultEl.className = 'claude-test-result fail';
                resultEl.textContent = 'Сетевая ошибка';
            });
        };

        card.body.appendChild(btn);
        card.body.appendChild(resultEl);
        wrap.appendChild(card.el);
    }

    // ── Helpers ─────────────────────────────────────────────────
    function _card(title) {
        var el = document.createElement('div');
        el.className = 'claude-card';
        var header = document.createElement('div');
        header.className = 'claude-card-header';
        header.textContent = title;
        var body = document.createElement('div');
        body.className = 'claude-card-body';
        el.appendChild(header);
        el.appendChild(body);
        return { el: el, header: header, body: body };
    }

    function _save(partial) {
        NexusAPI.put('/api/claude/settings', partial).catch(function(err) {
            console.error('Claude settings save error:', err);
        });
    }

    return { render: render };
})();
