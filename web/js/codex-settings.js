window.NexusCodexSettings = (function() {
    'use strict';

    var SANDBOX_OPTIONS = [
        { id: 'read-only',          label: 'Read-only',       desc: 'Codex can only read files' },
        { id: 'workspace-write',    label: 'Workspace-write', desc: 'Can write inside working directory' },
        { id: 'danger-full-access', label: 'Full access',     desc: 'Unrestricted filesystem access' }
    ];

    var APPROVAL_OPTIONS = [
        { id: 'untrusted',  label: 'Untrusted',  desc: 'Codex asks before every action' },
        { id: 'on-request', label: 'On request',  desc: 'Auto-approve safe, ask for risky' },
        { id: 'never',      label: 'Never',       desc: 'Auto-approve everything (--full-auto)' }
    ];

    var _settings = null;

    /* ── Public ──────────────────────────────────────────────── */
    function render(container) {
        container.innerHTML =
            '<h2 class="section-title">Codex</h2>' +
            '<div class="codex-cards" id="codex-cards">' +
            '<div style="text-align:center;padding:40px;color:var(--text-muted)">Loading...</div>' +
            '</div>';
        _load();
    }

    /* ── Data ────────────────────────────────────────────────── */
    function _load() {
        NexusAPI.get('/api/codex/settings').then(function(data) {
            _settings = data;
            _renderAll();
        }).catch(function() {
            document.getElementById('codex-cards').innerHTML =
                '<div style="text-align:center;padding:40px;color:var(--red)">Failed to load Codex settings</div>';
        });
    }

    function _save(partial) {
        NexusAPI.put('/api/codex/settings', partial).catch(function(err) {
            console.error('Codex settings save error:', err);
        });
    }

    /* ── Render all ──────────────────────────────────────────── */
    function _renderAll() {
        var wrap = document.getElementById('codex-cards');
        if (!wrap) return;
        wrap.innerHTML = '';

        _renderConnection(wrap);
        _renderModel(wrap);
        _renderSandbox(wrap);
        _renderApproval(wrap);
        _renderWorkDir(wrap);
        _renderTest(wrap);
    }

    /* ── Connection ──────────────────────────────────────────── */
    function _renderConnection(wrap) {
        var card = _card('Connection');
        var on = _settings.connected;
        card.body.innerHTML =
            '<div class="claude-conn-row">' +
                '<span class="claude-conn-dot ' + (on ? 'on' : 'off') + '"></span>' +
                '<span class="claude-conn-label">' + (on ? 'Codex CLI found' : 'Codex CLI not found') + '</span>' +
            '</div>';

        var btn = document.createElement('button');
        btn.className = 'crud-btn-submit';
        btn.textContent = 'Reconnect';
        btn.style.marginTop = '10px';
        btn.onclick = function() {
            btn.disabled = true;
            btn.textContent = '...';
            NexusAPI.post('/api/codex/reconnect').then(function() {
                _load();
            }).catch(function() {
                btn.disabled = false;
                btn.textContent = 'Reconnect';
            });
        };
        card.body.appendChild(btn);
        wrap.appendChild(card.el);
    }

    /* ── Model ───────────────────────────────────────────────── */
    function _renderModel(wrap) {
        var card = _card('Model');
        var models = _normalizeModelList(_settings.available_models);
        var current = (_settings.model || '').trim();

        var row = document.createElement('div');
        row.className = 'codex-model-row';

        var top = document.createElement('div');
        top.className = 'codex-model-top';

        var select = document.createElement('select');
        select.className = 'crud-input';
        select.innerHTML = '<option value="">Default (Codex CLI)</option>';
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
        input.placeholder = 'Custom model ID';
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
        hint.className = 'codex-hint';
        if (!_settings.connected) {
            hint.textContent = 'Codex CLI not found. Model list is unavailable.';
        } else if (_settings.models_error) {
            hint.textContent = 'Failed to load models from Codex CLI: ' + _settings.models_error;
        } else if (models.length) {
            hint.textContent = 'Loaded from Codex CLI (app-server model/list). Leave empty to use the default model.';
        } else {
            hint.textContent = 'No models reported by Codex CLI. You can still type a model ID manually.';
        }
        card.body.appendChild(hint);

        wrap.appendChild(card.el);
    }

    /* ── Sandbox ─────────────────────────────────────────────── */
    function _renderSandbox(wrap) {
        var card = _card('Sandbox');
        var current = _settings.sandbox || 'workspace-write';

        SANDBOX_OPTIONS.forEach(function(opt) {
            var item = _radioItem('sandbox', opt, current === opt.id);
            var radio = item.querySelector('input');
            radio.onchange = function() {
                if (radio.checked) {
                    _settings.sandbox = opt.id;
                    _save({ sandbox: opt.id });
                    card.body.querySelectorAll('.codex-radio-item').forEach(function(el) {
                        el.classList.remove('danger-active');
                    });
                    if (opt.id === 'danger-full-access') {
                        item.classList.add('danger-active');
                    }
                }
            };
            if (opt.id === 'danger-full-access' && current === opt.id) {
                item.classList.add('danger-active');
            }
            card.body.appendChild(item);
        });

        wrap.appendChild(card.el);
    }

    /* ── Approval ────────────────────────────────────────────── */
    function _renderApproval(wrap) {
        var card = _card('Approval Mode');
        var current = _settings.approval || 'never';

        APPROVAL_OPTIONS.forEach(function(opt) {
            var item = _radioItem('approval', opt, current === opt.id);
            var radio = item.querySelector('input');
            radio.onchange = function() {
                if (radio.checked) {
                    _settings.approval = opt.id;
                    _save({ approval: opt.id });
                }
            };
            card.body.appendChild(item);
        });

        wrap.appendChild(card.el);
    }

    /* ── Working directory ───────────────────────────────────── */
    function _renderWorkDir(wrap) {
        var card = _card('Working Directory');

        var input = document.createElement('input');
        input.className = 'crud-input';
        input.placeholder = 'Project path';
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
        hint.className = 'codex-hint';
        hint.textContent = 'Leave empty to use the server directory.';
        card.body.appendChild(hint);

        wrap.appendChild(card.el);
    }

    /* ── Test ────────────────────────────────────────────────── */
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

            NexusAPI.post('/api/codex/test').then(function(data) {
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

    /* ── Helpers ──────────────────────────────────────────────── */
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

    function _radioItem(groupName, opt, checked) {
        var item = document.createElement('div');
        item.className = 'codex-radio-item';

        var label = document.createElement('label');
        label.className = 'codex-radio-label';

        var radio = document.createElement('input');
        radio.type = 'radio';
        radio.name = groupName;
        radio.value = opt.id;
        radio.checked = checked;

        var text = document.createElement('span');
        text.className = 'codex-radio-text';
        text.innerHTML = '<strong>' + opt.label + '</strong>';
        if (opt.desc) {
            text.innerHTML += '<br><span class="codex-radio-desc">' + opt.desc + '</span>';
        }

        label.appendChild(radio);
        label.appendChild(text);
        item.appendChild(label);
        return item;
    }

    return { render: render };
})();
