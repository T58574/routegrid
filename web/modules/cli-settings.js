/**
 * @module cli-settings | Unified CLI backend settings (Claude, Codex, Cursor, GitHub, Copilot)
 * @screen settings
 * @api /api/{backend}/settings, /api/{backend}/reconnect, /api/{backend}/test
 * @deps nx-utils, nx-api
 * Replaces: claude-settings.js (243), codex-settings.js (337), cursor-settings.js (290), github-settings.js (153)
 */
window.NexusCLISettings = (function() {
    'use strict';

    // Each backend declares its cards (sections) declaratively
    var BACKENDS = {
        claude: {
            title: 'Claude Code',
            api: '/api/claude',
            cards: ['connection', 'model_preset', 'prompt', 'tools', 'test'],
            models_preset: [
                { id: '', label: 'Default' },
                { id: 'sonnet', label: 'Sonnet' },
                { id: 'opus', label: 'Opus' },
                { id: 'haiku', label: 'Haiku' }
            ],
            tools: ['Read', 'Write', 'Edit', 'Bash', 'WebSearch', 'WebFetch', 'Glob', 'Grep'],
        },
        codex: {
            title: 'Codex',
            api: '/api/codex',
            cards: ['connection', 'model_select', 'radio_sandbox', 'radio_approval', 'workdir', 'test'],
            radio_sandbox: {
                key: 'sandbox', default: 'workspace-write',
                options: [
                    { id: 'read-only',          label: 'Read-only',       desc: 'Codex can only read files' },
                    { id: 'workspace-write',    label: 'Workspace-write', desc: 'Can write inside working directory' },
                    { id: 'danger-full-access', label: 'Full access',     desc: 'Unrestricted filesystem access' }
                ]
            },
            radio_approval: {
                key: 'approval', default: 'never',
                options: [
                    { id: 'untrusted',  label: 'Untrusted',  desc: 'Asks before every action' },
                    { id: 'on-request', label: 'On request', desc: 'Auto-approve safe, ask for risky' },
                    { id: 'never',      label: 'Never',      desc: 'Auto-approve everything' }
                ]
            },
        },
        cursor: {
            title: 'Cursor CLI',
            api: '/api/cursor',
            cards: ['connection', 'model_select', 'text_cmd', 'toggle_print', 'workdir', 'test'],
            text_cmd: { key: 'cmd', placeholder: 'CLI command name (default: agent)', default: 'agent' },
            toggle_print: { key: 'print_mode', label: 'Use --print', desc: 'Non-interactive print mode' },
        },
        github: {
            title: 'GitHub CLI',
            api: '/api/github',
            cards: ['connection', 'workdir', 'test'],
            connectedLabel: 'GitHub CLI (gh) found',
            disconnectedLabel: 'GitHub CLI (gh) not found',
            showAuthStatus: true,
        },
    };

    // --- Renderers: one per card type ---

    function _renderConnection(wrap, cfg, settings, reload) {
        var card = NX.card(cfg.connectedLabel ? 'Connection' : 'Подключение');
        var on = !!settings.connected;
        var onLabel = cfg.connectedLabel || (cfg.title + ' found');
        var offLabel = cfg.disconnectedLabel || (cfg.title + ' not found');
        card.body.innerHTML =
            '<div class="claude-conn-row">' +
                '<span class="claude-conn-dot ' + (on ? 'on' : 'off') + '"></span>' +
                '<span class="claude-conn-label">' + (on ? onLabel : offLabel) + '</span>' +
            '</div>';
        if (cfg.showAuthStatus && settings.auth_status) {
            var info = NX.el('div', 'cursor-hint');
            info.style.cssText = 'margin-top:8px;white-space:pre-wrap';
            info.textContent = settings.auth_status;
            card.body.appendChild(info);
        }
        var btn = NX.el('button', 'crud-btn-submit');
        btn.textContent = 'Переподключить';
        btn.style.marginTop = '10px';
        btn.onclick = function() {
            btn.disabled = true; btn.textContent = '...';
            NexusAPI.post(cfg.api + '/reconnect').then(reload).catch(function() {
                btn.disabled = false; btn.textContent = 'Переподключить';
            });
        };
        card.body.appendChild(btn);
        wrap.appendChild(card.el);
    }

    function _renderModelPreset(wrap, cfg, settings, save) {
        var card = NX.card('Модель');
        var row = NX.el('div', 'claude-model-row');
        cfg.models_preset.forEach(function(m) {
            var btn = NX.el('button', 'claude-model-btn');
            btn.textContent = m.label;
            if (settings.model === m.id) btn.classList.add('active');
            btn.onclick = function() {
                row.querySelectorAll('.claude-model-btn').forEach(function(b) { b.classList.remove('active'); });
                btn.classList.add('active');
                save({ model: m.id });
            };
            row.appendChild(btn);
        });
        card.body.appendChild(row);
        var input = NX.el('input', 'crud-input');
        input.placeholder = 'Или введите ID модели';
        var isPreset = cfg.models_preset.some(function(m) { return m.id === settings.model; });
        if (!isPreset && settings.model) input.value = settings.model;
        input.onchange = function() {
            var val = input.value.trim();
            if (val) {
                row.querySelectorAll('.claude-model-btn').forEach(function(b) { b.classList.remove('active'); });
                save({ model: val });
            }
        };
        card.body.appendChild(input);
        wrap.appendChild(card.el);
    }

    function _renderModelSelect(wrap, cfg, settings, save, reload) {
        var card = NX.card('Model');
        var models = NX.normalizeModelList(settings.available_models);
        var current = (settings.model || '').trim();
        var row = NX.el('div', 'codex-model-row');
        var top = NX.el('div', 'codex-model-top');

        var select = NX.el('select', 'crud-input');
        select.innerHTML = '<option value="">Default</option>';
        models.forEach(function(m) {
            var opt = document.createElement('option');
            opt.value = m.id;
            opt.textContent = m.label + (m.is_default ? ' (default)' : '');
            select.appendChild(opt);
        });
        select.value = models.some(function(m) { return m.id === current; }) ? current : '';

        var input = NX.el('input', 'crud-input');
        input.placeholder = 'Custom model ID';
        input.value = current;

        select.onchange = function() {
            input.value = select.value;
            save({ model: select.value.trim() });
        };
        input.onchange = function() {
            var val = input.value.trim();
            select.value = models.some(function(m) { return m.id === val; }) ? val : '';
            save({ model: val });
        };

        var refreshBtn = NX.el('button', 'crud-btn-submit');
        refreshBtn.textContent = 'Refresh';
        refreshBtn.onclick = function() { refreshBtn.disabled = true; refreshBtn.textContent = '...'; reload(); };

        top.appendChild(select);
        top.appendChild(refreshBtn);
        row.appendChild(top);
        row.appendChild(input);
        card.body.appendChild(row);

        var hint = NX.el('div', 'codex-hint');
        if (!settings.connected) hint.textContent = 'CLI not found. Model list unavailable.';
        else if (settings.models_error) hint.textContent = 'Error: ' + settings.models_error;
        else if (models.length) hint.textContent = 'Leave empty for default model.';
        else hint.textContent = 'No models reported. Type ID manually.';
        card.body.appendChild(hint);
        wrap.appendChild(card.el);
    }

    function _renderRadio(wrap, cfg, settings, save, radioCfg) {
        var card = NX.card(radioCfg.key.charAt(0).toUpperCase() + radioCfg.key.slice(1));
        var current = settings[radioCfg.key] || radioCfg.default;
        radioCfg.options.forEach(function(opt) {
            var item = NX.el('div', 'codex-radio-item');
            var label = NX.el('label', 'codex-radio-label');
            var radio = document.createElement('input');
            radio.type = 'radio'; radio.name = radioCfg.key; radio.value = opt.id; radio.checked = current === opt.id;
            var text = NX.el('span', 'codex-radio-text');
            text.innerHTML = '<strong>' + opt.label + '</strong>' + (opt.desc ? '<br><span class="codex-radio-desc">' + opt.desc + '</span>' : '');
            label.appendChild(radio); label.appendChild(text); item.appendChild(label);
            radio.onchange = function() {
                if (radio.checked) {
                    var patch = {}; patch[radioCfg.key] = opt.id; save(patch);
                    card.body.querySelectorAll('.codex-radio-item').forEach(function(el) { el.classList.remove('danger-active'); });
                    if (opt.id === 'danger-full-access') item.classList.add('danger-active');
                }
            };
            if (opt.id === 'danger-full-access' && current === opt.id) item.classList.add('danger-active');
            card.body.appendChild(item);
        });
        wrap.appendChild(card.el);
    }

    function _renderWorkDir(wrap, cfg, settings, save) {
        var card = NX.card('Working Directory');
        var input = NX.el('input', 'crud-input');
        input.placeholder = 'Project path (optional)';
        input.value = settings.working_dir || '';
        input.oninput = NX.debounce(function() { save({ working_dir: input.value.trim() }); }, 800);
        card.body.appendChild(input);
        card.body.appendChild(NX.el('div', 'codex-hint', 'Leave empty for server directory.'));
        wrap.appendChild(card.el);
    }

    function _renderPrompt(wrap, cfg, settings, save) {
        var card = NX.card('Системный промпт');
        var area = NX.el('textarea', 'crud-input claude-prompt-area');
        area.placeholder = 'Пустое = промпт по умолчанию';
        area.value = settings.system_prompt || '';
        area.oninput = NX.debounce(function() { save({ system_prompt: area.value }); }, 800);
        card.body.appendChild(area);
        card.body.appendChild(NX.el('div', 'codex-hint', 'Изменения применяются при следующем сообщении.'));
        wrap.appendChild(card.el);
    }

    function _renderTools(wrap, cfg, settings, save) {
        var card = NX.card('Разрешённые инструменты');
        var grid = NX.el('div', 'claude-tools-grid');
        var current = settings.allowed_tools || cfg.tools;
        cfg.tools.forEach(function(tool) {
            var item = NX.el('div', 'claude-tool-item');
            var cb = document.createElement('input');
            cb.type = 'checkbox'; cb.id = 'tool-' + tool; cb.checked = current.indexOf(tool) >= 0;
            cb.onchange = function() {
                var tools = [];
                grid.querySelectorAll('input[type="checkbox"]').forEach(function(c) {
                    if (c.checked) tools.push(c.id.replace('tool-', ''));
                });
                save({ allowed_tools: tools });
            };
            var label = NX.el('label');
            label.htmlFor = 'tool-' + tool; label.textContent = tool;
            item.appendChild(cb); item.appendChild(label); grid.appendChild(item);
        });
        card.body.appendChild(grid);
        wrap.appendChild(card.el);
    }

    function _renderTest(wrap, cfg) {
        var card = NX.card('Тест подключения');
        var btn = NX.el('button', 'crud-btn-submit');
        btn.textContent = 'Тестировать';
        var resultEl = NX.el('div');
        btn.onclick = function() {
            btn.disabled = true; btn.textContent = 'Тестирую...';
            resultEl.className = ''; resultEl.textContent = '';
            NexusAPI.post(cfg.api + '/test').then(function(data) {
                btn.disabled = false; btn.textContent = 'Тестировать';
                resultEl.className = 'claude-test-result ' + (data.ok ? 'ok' : 'fail');
                resultEl.textContent = data.ok ? 'OK — ' + (data.latency_ms || data.version || 'connected') : 'Ошибка: ' + (data.error || 'unknown');
            }).catch(function() {
                btn.disabled = false; btn.textContent = 'Тестировать';
                resultEl.className = 'claude-test-result fail';
                resultEl.textContent = 'Сетевая ошибка';
            });
        };
        card.body.appendChild(btn); card.body.appendChild(resultEl);
        wrap.appendChild(card.el);
    }

    function _renderTextInput(wrap, cfg, settings, save, inputCfg) {
        var card = NX.card(inputCfg.key.charAt(0).toUpperCase() + inputCfg.key.slice(1));
        var input = NX.el('input', 'crud-input');
        input.placeholder = inputCfg.placeholder || '';
        input.value = settings[inputCfg.key] || inputCfg.default || '';
        input.oninput = NX.debounce(function() {
            var patch = {}; patch[inputCfg.key] = input.value.trim() || inputCfg.default || '';
            save(patch);
        }, 500);
        card.body.appendChild(input);
        wrap.appendChild(card.el);
    }

    function _renderToggle(wrap, cfg, settings, save, toggleCfg) {
        var card = NX.card(toggleCfg.label);
        var row = NX.el('div', 'cursor-toggle-row');
        var cb = document.createElement('input');
        cb.type = 'checkbox'; cb.checked = !!settings[toggleCfg.key];
        cb.onchange = function() {
            var patch = {}; patch[toggleCfg.key] = !!cb.checked; save(patch);
        };
        var label = NX.el('div');
        label.innerHTML = '<strong>' + toggleCfg.label + '</strong>' +
            (toggleCfg.desc ? '<div class="cursor-hint" style="margin-top:4px">' + toggleCfg.desc + '</div>' : '');
        row.appendChild(cb); row.appendChild(label);
        card.body.appendChild(row);
        wrap.appendChild(card.el);
    }

    // Card type → renderer mapping
    var CARD_RENDERERS = {
        connection:    function(w, c, s, sv, rl) { _renderConnection(w, c, s, rl); },
        model_preset:  function(w, c, s, sv)     { _renderModelPreset(w, c, s, sv); },
        model_select:  function(w, c, s, sv, rl) { _renderModelSelect(w, c, s, sv, rl); },
        prompt:        function(w, c, s, sv)     { _renderPrompt(w, c, s, sv); },
        tools:         function(w, c, s, sv)     { _renderTools(w, c, s, sv); },
        test:          function(w, c, s)         { _renderTest(w, c); },
        workdir:       function(w, c, s, sv)     { _renderWorkDir(w, c, s, sv); },
    };

    // --- Main render ---
    function renderBackend(backendId, container) {
        var cfg = BACKENDS[backendId];
        if (!cfg) { container.innerHTML = NX.error('Unknown backend: ' + backendId); return; }

        var wrapId = backendId + '-cards';
        container.innerHTML = '<h2 class="section-title">' + cfg.title + '</h2>' +
            '<div class="claude-cards" id="' + wrapId + '">' + NX.loading() + '</div>';

        function load() {
            NexusAPI.get(cfg.api + '/settings').then(function(settings) {
                var wrap = document.getElementById(wrapId);
                if (!wrap) return;
                wrap.innerHTML = '';

                var save = function(partial) {
                    NexusAPI.put(cfg.api + '/settings', partial).catch(function(err) {
                        console.error(cfg.title + ' save error:', err);
                    });
                };

                cfg.cards.forEach(function(cardType) {
                    // Handle radio_* and toggle_* and text_* dynamically
                    if (cardType.startsWith('radio_')) {
                        var radioCfg = cfg[cardType];
                        if (radioCfg) _renderRadio(wrap, cfg, settings, save, radioCfg);
                    } else if (cardType.startsWith('toggle_')) {
                        var toggleCfg = cfg[cardType];
                        if (toggleCfg) _renderToggle(wrap, cfg, settings, save, toggleCfg);
                    } else if (cardType.startsWith('text_')) {
                        var textCfg = cfg[cardType];
                        if (textCfg) _renderTextInput(wrap, cfg, settings, save, textCfg);
                    } else if (CARD_RENDERERS[cardType]) {
                        CARD_RENDERERS[cardType](wrap, cfg, settings, save, load);
                    }
                });
            }).catch(function() {
                var wrap = document.getElementById(wrapId);
                if (wrap) wrap.innerHTML = NX.error('Не удалось загрузить настройки ' + cfg.title);
            });
        }
        load();
    }

    // Compatibility layer — old modules redirected here
    return {
        renderBackend: renderBackend,
        BACKENDS: BACKENDS,
    };
})();

// Backward-compatible wrappers (settings.js references these)
window.NexusClaudeSettings  = { render: function(c) { NexusCLISettings.renderBackend('claude', c); } };
window.NexusCodexSettings   = { render: function(c) { NexusCLISettings.renderBackend('codex', c); } };
window.NexusCursorSettings  = { render: function(c) { NexusCLISettings.renderBackend('cursor', c); } };
window.NexusGitHubSettings  = { render: function(c) { NexusCLISettings.renderBackend('github', c); } };
