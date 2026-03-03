window.NexusOrchestrator = (function() {
    'use strict';

    var _ws = null;
    var _roles = [];
    var _templates = [];
    var _agents = [];
    var _running = false;

    function render(container) {
        container.innerHTML =
            '<div class="orch-page">' +
                '<h2 class="section-title">Multi-Agent Orchestrator</h2>' +
                '<div class="orch-grid">' +
                    '<div class="orch-card">' +
                        '<div class="orch-card-title">Run</div>' +
                        '<div class="orch-row">' +
                            '<label class="orch-label">Mode</label>' +
                            '<select id="orch-mode" class="crud-input">' +
                                '<option value="task_chain">Task Chain</option>' +
                                '<option value="pipeline">Pipeline</option>' +
                                '<option value="orchestration">Orchestration</option>' +
                                '<option value="agentic_loop">Agentic Loop</option>' +
                            '</select>' +
                        '</div>' +
                        '<div class="orch-row">' +
                            '<label class="orch-label">Max rounds</label>' +
                            '<input id="orch-rounds" class="crud-input" type="number" min="1" max="10" value="3" />' +
                        '</div>' +
                        '<div class="orch-row">' +
                            '<label class="orch-label">Goal</label>' +
                            '<textarea id="orch-goal" class="crud-input orch-goal" placeholder="Describe the task for the multi-agent run..."></textarea>' +
                        '</div>' +
                        '<div id="orch-recommend" class="orch-recommend" style="display:none"></div>' +
                        '<div class="orch-actions">' +
                            '<button id="orch-run-btn" class="crud-btn-submit">Run</button>' +
                            '<button id="orch-stop-btn" class="crud-btn-cancel">Reset Log</button>' +
                        '</div>' +
                    '</div>' +
                    '<div class="orch-card">' +
                        '<div class="orch-card-title">Agents</div>' +
                        '<div id="orch-agents"></div>' +
                        '<div class="orch-actions">' +
                            '<button id="orch-add-agent" class="crud-btn-submit">Add Agent</button>' +
                        '</div>' +
                    '</div>' +
                '</div>' +
                '<div class="orch-card orch-log-card">' +
                    '<div class="orch-card-title">Execution</div>' +
                    '<div id="orch-log" class="orch-log"></div>' +
                    '<div id="orch-result" class="orch-result"></div>' +
                '</div>' +
            '</div>';

        _bindEvents();
        _loadMetadata();
        _ensureSocket();
    }

    var _recommendTimer = null;

    function _bindEvents() {
        document.getElementById('orch-run-btn').addEventListener('click', _run);
        document.getElementById('orch-stop-btn').addEventListener('click', function() {
            _clearLog();
            _setRunning(false);
        });
        document.getElementById('orch-add-agent').addEventListener('click', function() {
            _agents.push(_newAgent());
            _renderAgents();
        });
        // Auto-recommend mode on goal input (debounced 600ms)
        document.getElementById('orch-goal').addEventListener('input', function() {
            clearTimeout(_recommendTimer);
            var goal = this.value.trim();
            if (!goal || goal.length < 10) {
                var box = document.getElementById('orch-recommend');
                if (box) box.style.display = 'none';
                return;
            }
            _recommendTimer = setTimeout(function() { _fetchRecommend(goal); }, 600);
        });
    }

    function _fetchRecommend(goal) {
        NexusAPI.post('/api/orchestrator/recommend', { goal: goal })
            .then(function(res) {
                var box = document.getElementById('orch-recommend');
                if (!box || !res || !res.mode) return;
                box.innerHTML =
                    '<span class="orch-rec-emoji">' + (res.emoji || '💡') + '</span> ' +
                    '<span class="orch-rec-mode">Recommended: <b>' + _esc(res.mode) + '</b></span> ' +
                    '<span class="orch-rec-reason">' + _esc(res.reason || '') + '</span> ' +
                    '<button class="orch-rec-apply" id="orch-rec-apply">Apply</button>';
                box.style.display = 'flex';
                document.getElementById('orch-rec-apply').addEventListener('click', function() {
                    var sel = document.getElementById('orch-mode');
                    if (sel) sel.value = res.mode;
                    box.style.display = 'none';
                });
            })
            .catch(function() {});
    }

    function _loadMetadata() {
        Promise.all([
            NexusAPI.get('/api/orchestrator/roles'),
            NexusAPI.get('/api/orchestrator/templates')
        ]).then(function(results) {
            _roles = (results[0] && results[0].roles) ? results[0].roles : [];
            _templates = (results[1] && results[1].templates) ? results[1].templates : [];
            if (!_agents.length) _agents = _defaultAgents();
            _renderAgents();
        }).catch(function(err) {
            console.error('Orchestrator metadata load failed:', err);
            if (!_agents.length) _agents = _defaultAgents();
            _renderAgents();
        });
    }

    function _defaultAgents() {
        if (_templates && _templates.length >= 3) {
            return [
                _cloneTemplate(_templates[0]),
                _cloneTemplate(_templates[2]),
                _cloneTemplate(_templates[3] || _templates[1]),
            ];
        }
        return [
            { id: _id(), name: 'Planner', backend: 'provider_api', role: 'planner', provider: '', model: '', system_prompt: '' },
            { id: _id(), name: 'Claude Worker', backend: 'claude_code_cli', role: 'builder', provider: '', model: '', system_prompt: '' },
            { id: _id(), name: 'Codex Worker', backend: 'codex_cli', role: 'builder', provider: '', model: '', system_prompt: '' },
        ];
    }

    function _cloneTemplate(t) {
        return {
            id: _id(),
            name: t.name || 'Agent',
            backend: t.backend || 'provider_api',
            role: t.role || 'analyst',
            provider: t.provider || '',
            model: t.model || '',
            system_prompt: '',
        };
    }

    function _newAgent() {
        if (_templates && _templates.length) return _cloneTemplate(_templates[0]);
        return { id: _id(), name: 'Agent', backend: 'provider_api', role: 'analyst', provider: '', model: '', system_prompt: '' };
    }

    function _renderAgents() {
        var wrap = document.getElementById('orch-agents');
        if (!wrap) return;
        wrap.innerHTML = '';
        _agents.forEach(function(agent, idx) {
            var row = document.createElement('div');
            row.className = 'orch-agent';
            row.innerHTML =
                '<div class="orch-agent-top">' +
                    '<input class="crud-input orch-agent-name" data-k="name" value="' + _esc(agent.name) + '" />' +
                    '<button class="crud-btn-cancel orch-remove" data-i="' + idx + '">Remove</button>' +
                '</div>' +
                '<div class="orch-agent-grid">' +
                    '<select class="crud-input" data-k="backend">' +
                        _opt('provider_api', 'Provider API', agent.backend) +
                        _opt('claude_code_cli', 'Claude Code CLI', agent.backend) +
                        _opt('codex_cli', 'Codex CLI', agent.backend) +
                    '</select>' +
                    '<select class="crud-input" data-k="role">' + _roleOptions(agent.role) + '</select>' +
                    '<input class="crud-input" data-k="provider" placeholder="provider (optional)" value="' + _esc(agent.provider || '') + '" />' +
                    '<input class="crud-input" data-k="model" placeholder="model (optional)" value="' + _esc(agent.model || '') + '" />' +
                '</div>' +
                '<textarea class="crud-input orch-system" data-k="system_prompt" placeholder="extra system prompt (optional)">' + _esc(agent.system_prompt || '') + '</textarea>';
            wrap.appendChild(row);

            row.querySelectorAll('[data-k]').forEach(function(input) {
                var sync = function() {
                    var k = this.dataset.k;
                    _agents[idx][k] = this.value;
                };
                input.addEventListener('input', sync);
                input.addEventListener('change', sync);
            });
            row.querySelector('.orch-remove').addEventListener('click', function() {
                _agents.splice(idx, 1);
                _renderAgents();
            });
        });
    }

    function _roleOptions(current) {
        var source = _roles.length ? _roles : [
            { id: 'analyst' }, { id: 'planner' }, { id: 'builder' }, { id: 'reviewer' }
        ];
        return source.map(function(r) {
            return _opt(r.id, r.id, current);
        }).join('');
    }

    function _run() {
        if (_running) return;
        var goal = (document.getElementById('orch-goal').value || '').trim();
        if (!goal) {
            _appendLog('Goal is required');
            return;
        }
        if (!_agents.length) {
            _appendLog('Add at least one agent');
            return;
        }

        _clearLog();
        _setRunning(true);
        _ensureSocket();

        var mode = document.getElementById('orch-mode').value;
        var rounds = parseInt(document.getElementById('orch-rounds').value || '3', 10);
        if (!Number.isFinite(rounds)) rounds = 3;
        rounds = Math.max(1, Math.min(10, rounds));

        var payload = {
            type: 'run',
            mode: mode,
            goal: goal,
            max_rounds: rounds,
            agents: _agents.map(function(a) {
                return {
                    id: a.id || _id(),
                    name: a.name || 'Agent',
                    backend: a.backend || 'provider_api',
                    role: a.role || 'analyst',
                    provider: a.provider || '',
                    model: a.model || '',
                    system_prompt: a.system_prompt || '',
                };
            }),
        };

        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(JSON.stringify(payload));
        } else {
            _appendLog('Orchestrator socket is not connected');
            _setRunning(false);
        }
    }

    function _ensureSocket() {
        if (_ws && (_ws.readyState === WebSocket.OPEN || _ws.readyState === WebSocket.CONNECTING)) return;
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        var token = NexusAPI.getToken ? NexusAPI.getToken() : '';
        var url = proto + '//' + location.host + '/ws/orchestrator' + (token ? ('?token=' + encodeURIComponent(token)) : '');
        _ws = new WebSocket(url);
        _ws.onopen = function() {
            _appendLog('Socket connected');
        };
        _ws.onmessage = function(e) {
            var msg;
            try { msg = JSON.parse(e.data); } catch (err) { return; }
            _handleEvent(msg);
        };
        _ws.onclose = function() {
            _appendLog('Socket disconnected');
            if (_running) _setRunning(false);
            setTimeout(_ensureSocket, 1200);
        };
        _ws.onerror = function() {};
    }

    function _handleEvent(msg) {
        var type = msg.type;
        if (type === 'run_started') {
            _appendLog('Run started: ' + (msg.mode || 'unknown'));
            return;
        }
        if (type === 'step_done') {
            var label = '[' + (msg.index || '?') + '/' + (msg.total || '?') + '] ' +
                (msg.agent_name || 'Agent') + ' (' + (msg.backend || '') + ')';
            _appendLog(label + '\n' + (msg.preview || ''));
            return;
        }
        if (type === 'run_done') {
            var result = document.getElementById('orch-result');
            if (result) {
                result.innerHTML = '<div class="orch-result-title">Final Output</div><pre>' + _esc(msg.final_output || '') + '</pre>';
            }
            _appendLog('Run complete');
            _setRunning(false);
            return;
        }
        if (type === 'error') {
            _appendLog('Error: ' + (msg.message || 'unknown'));
            _setRunning(false);
        }
    }

    function _appendLog(text) {
        var log = document.getElementById('orch-log');
        if (!log) return;
        var block = document.createElement('pre');
        block.textContent = text;
        log.appendChild(block);
        log.scrollTop = log.scrollHeight;
    }

    function _clearLog() {
        var log = document.getElementById('orch-log');
        var result = document.getElementById('orch-result');
        if (log) log.innerHTML = '';
        if (result) result.innerHTML = '';
    }

    function _setRunning(on) {
        _running = !!on;
        var runBtn = document.getElementById('orch-run-btn');
        if (runBtn) {
            runBtn.disabled = _running;
            runBtn.textContent = _running ? 'Running...' : 'Run';
        }
    }

    function _opt(value, label, current) {
        var sel = String(value) === String(current) ? ' selected' : '';
        return '<option value="' + _esc(value) + '"' + sel + '>' + _esc(label) + '</option>';
    }

    function _esc(s) {
        return String(s || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function _id() {
        return 'a_' + Math.random().toString(36).slice(2, 10);
    }

    return { render: render };
})();
