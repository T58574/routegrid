window.NexusCursorSettings = (function() {
    'use strict';

    var _settings = null;

    function render(container) {
        container.innerHTML =
            '<h2 class="section-title">Cursor CLI</h2>' +
            '<div class="cursor-cards" id="cursor-cards">' +
            '<div style="text-align:center;padding:40px;color:var(--text-muted)">Loading...</div>' +
            '</div>';
        _load();
    }

    function _load() {
        NexusAPI.get('/api/cursor/settings').then(function(data) {
            _settings = data;
            _renderAll();
        }).catch(function() {
            var el = document.getElementById('cursor-cards');
            if (el) el.innerHTML = '<div style="text-align:center;padding:40px;color:var(--red)">Failed to load Cursor settings</div>';
        });
    }

    function _save(partial) {
        NexusAPI.put('/api/cursor/settings', partial).catch(function(err) {
            console.error('Cursor settings save error:', err);
        });
    }

    function _renderAll() {
        var wrap = document.getElementById('cursor-cards');
        if (!wrap) return;
        wrap.innerHTML = '';

        _renderConnection(wrap);
        _renderModel(wrap);
        _renderCommand(wrap);
        _renderPrintMode(wrap);
        _renderWorkDir(wrap);
        _renderTest(wrap);
    }

    function _renderConnection(wrap) {
        var card = _card('Connection');
        var on = !!_settings.connected;
        card.body.innerHTML =
            '<div class="claude-conn-row">' +
                '<span class="claude-conn-dot ' + (on ? 'on' : 'off') + '"></span>' +
                '<span class="claude-conn-label">' + (on ? 'Cursor CLI found' : 'Cursor CLI not found') + '</span>' +
            '</div>';

        var btn = document.createElement('button');
        btn.className = 'crud-btn-submit';
        btn.textContent = 'Reconnect';
        btn.style.marginTop = '10px';
        btn.onclick = function() {
            btn.disabled = true;
            btn.textContent = '...';
            NexusAPI.post('/api/cursor/reconnect').then(function() {
                _load();
            }).catch(function() {
                btn.disabled = false;
                btn.textContent = 'Reconnect';
            });
        };
        card.body.appendChild(btn);
        wrap.appendChild(card.el);
    }

    function _renderModel(wrap) {
        var card = _card('Model');
        var models = _normalizeModelList(_settings.available_models);
        var current = (_settings.model || '').trim();

        var row = document.createElement('div');
        row.className = 'cursor-model-row';

        var top = document.createElement('div');
        top.className = 'cursor-model-top';

        var select = document.createElement('select');
        select.className = 'crud-input';
        select.innerHTML = '<option value="">Default (Cursor CLI)</option>';
        models.forEach(function(m) {
            var opt = document.createElement('option');
            opt.value = m.id;
            opt.textContent = m.label + (m.is_default ? ' (default)' : '');
            select.appendChild(opt);
        });
        select.value = models.some(function(m) { return m.id === current; }) ? current : '';
        select.onchange = function() {
            var val = (select.value || '').trim();
            _settings.model = val;
            input.value = val;
            _save({ model: val });
        };
        top.appendChild(select);

        var refreshBtn = document.createElement('button');
        refreshBtn.className = 'crud-btn-submit';
        refreshBtn.textContent = 'Refresh';
        refreshBtn.onclick = function() {
            refreshBtn.disabled = true;
            refreshBtn.textContent = '...';
            _load();
        };
        top.appendChild(refreshBtn);
        row.appendChild(top);

        var input = document.createElement('input');
        input.className = 'crud-input';
        input.placeholder = 'Custom model ID (e.g. gpt-5.2)';
        input.value = current;
        input.onchange = function() {
            var val = input.value.trim();
            _settings.model = val;
            select.value = models.some(function(m) { return m.id === val; }) ? val : '';
            _save({ model: val });
        };
        row.appendChild(input);

        card.body.appendChild(row);

        var hint = document.createElement('div');
        hint.className = 'cursor-hint';
        if (!_settings.connected) {
            hint.textContent = 'Cursor CLI not found. Model list is unavailable.';
        } else if (_settings.models_error) {
            hint.textContent = 'Failed to load models from Cursor CLI: ' + _settings.models_error;
        } else if (models.length) {
            hint.textContent = 'Loaded from Cursor CLI (best-effort). Leave empty to use the default model.';
        } else {
            hint.textContent = 'No models reported by Cursor CLI. You can still type a model ID manually.';
        }
        card.body.appendChild(hint);

        wrap.appendChild(card.el);
    }

    function _renderCommand(wrap) {
        var card = _card('Command');
        var input = document.createElement('input');
        input.className = 'crud-input';
        input.placeholder = 'CLI command name (default: agent)';
        input.value = (_settings.cmd || 'agent');

        var timer = null;
        input.oninput = function() {
            if (timer) clearTimeout(timer);
            timer = setTimeout(function() {
                var val = input.value.trim() || 'agent';
                _settings.cmd = val;
                _save({ cmd: val });
            }, 500);
        };

        card.body.appendChild(input);
        var hint = document.createElement('div');
        hint.className = 'cursor-hint';
        hint.textContent = 'Set this if your Cursor CLI command is not named "agent" in PATH.';
        card.body.appendChild(hint);
        wrap.appendChild(card.el);
    }

    function _renderPrintMode(wrap) {
        var card = _card('Non-interactive / Print mode');
        var row = document.createElement('div');
        row.className = 'cursor-toggle-row';

        var cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = !!_settings.print_mode;
        cb.onchange = function() {
            _settings.print_mode = !!cb.checked;
            _save({ print_mode: !!cb.checked });
        };

        var label = document.createElement('div');
        label.innerHTML = '<strong>Use --print</strong><div class="cursor-hint" style="margin-top:4px">If your CLI does not support <code>--print</code>, disable this. NEXUS will also auto-retry without it on flag errors.</div>';

        row.appendChild(cb);
        row.appendChild(label);
        card.body.appendChild(row);
        wrap.appendChild(card.el);
    }

    function _renderWorkDir(wrap) {
        var card = _card('Working Directory');
        var input = document.createElement('input');
        input.className = 'crud-input';
        input.placeholder = 'Project path (optional)';
        input.value = _settings.working_dir || '';

        var timer = null;
        input.oninput = function() {
            if (timer) clearTimeout(timer);
            timer = setTimeout(function() {
                var val = input.value.trim();
                _settings.working_dir = val;
                _save({ working_dir: val });
            }, 800);
        };
        card.body.appendChild(input);

        var hint = document.createElement('div');
        hint.className = 'cursor-hint';
        hint.textContent = 'Leave empty to run in the server working directory.';
        card.body.appendChild(hint);

        wrap.appendChild(card.el);
    }

    function _renderTest(wrap) {
        var card = _card('Test Connection');
        var btn = document.createElement('button');
        btn.className = 'crud-btn-submit';
        btn.textContent = 'Test';

        var resultEl = document.createElement('div');

        btn.onclick = function() {
            btn.disabled = true;
            btn.textContent = 'Testing...';
            resultEl.className = '';
            resultEl.textContent = '';

            NexusAPI.post('/api/cursor/test').then(function(data) {
                btn.disabled = false;
                btn.textContent = 'Test';
                resultEl.className = 'claude-test-result ' + (data.ok ? 'ok' : 'fail');
                if (data.ok) {
                    resultEl.textContent = 'OK — ' + (data.version || 'connected');
                } else {
                    resultEl.textContent = 'Error: ' + (data.error || 'unknown');
                }
            }).catch(function() {
                btn.disabled = false;
                btn.textContent = 'Test';
                resultEl.className = 'claude-test-result fail';
                resultEl.textContent = 'Network error';
            });
        };

        card.body.appendChild(btn);
        card.body.appendChild(resultEl);
        wrap.appendChild(card.el);
    }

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

    function _normalizeModelList(raw) {
        if (!Array.isArray(raw)) return [];
        var seen = {};
        var out = [];
        raw.forEach(function(item) {
            var id = '';
            var label = '';
            var isDefault = false;

            if (typeof item === 'string') {
                id = item.trim();
                label = id;
            } else if (item && typeof item === 'object') {
                id = String(item.id || item.model || '').trim();
                label = String(item.label || item.displayName || id).trim();
                isDefault = Boolean(item.is_default || item.isDefault);
            }

            if (!id || seen[id]) return;
            seen[id] = true;
            out.push({ id: id, label: label || id, is_default: isDefault });
        });
        return out;
    }

    return { render: render };
})();

