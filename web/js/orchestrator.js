window.NexusOrchestrator = (function() {
    'use strict';

    var _ws = null;
    var _socket = 'disconnected';
    var _roles = [];
    var _templates = [];
    var _agents = [];
    var _running = false;
    var _opts = {};
    var _sessionOverride = '';
    var _tick = null;
    var _state = {
        runId: '',
        sessionId: '',
        status: 'idle',
        mode: '',
        stepsDone: 0,
        stepsTotal: 0,
        startedAt: 0,
        doneAgents: {},
        activeAgent: '',
    };

    function render(container, options) {
        _opts = _normOptions(options || {});
        container.innerHTML =
            '<div class="orch-page ' + (_opts.embedded ? 'orch-embedded' : '') + '">' +
                '<h2 class="section-title">Multi-Agent Orchestrator</h2>' +
                '<div class="orch-layout">' +
                    '<div class="orch-card">' +
                        '<div class="orch-card-title">Control</div>' +
                        '<label class="orch-label">Goal</label>' +
                        '<textarea id="orch-goal" class="crud-input orch-goal" placeholder="Describe objective..."></textarea>' +
                        '<div id="orch-recommend" class="orch-recommend" style="display:none"></div>' +
                        '<div class="orch-inline-fields">' +
                            '<div><label class="orch-label">Mode</label><select id="orch-mode" class="crud-input"><option value="task_chain">Task Chain</option><option value="pipeline">Pipeline</option><option value="orchestration">Orchestration</option><option value="agentic_loop">Agentic Loop</option></select></div>' +
                            '<div><label class="orch-label">Rounds</label><input id="orch-rounds" class="crud-input" type="number" min="1" max="10" value="3" /></div>' +
                        '</div>' +
                        '<label class="orch-exec-toggle"><input id="orch-apply" type="checkbox" checked /> Execute code changes in workspace</label>' +
                        '<div class="orch-card-subtitle">Agents</div>' +
                        '<div id="orch-agents" class="orch-agents"></div>' +
                        '<div class="orch-actions"><button id="orch-add-agent" class="crud-btn-cancel">Add Agent</button><button id="orch-run-btn" class="crud-btn-submit">Run</button><button id="orch-clear-btn" class="crud-btn-cancel">Clear</button></div>' +
                    '</div>' +
                    '<div class="orch-card">' +
                        '<div class="orch-live-top"><div class="orch-card-title">Live Telemetry</div><div class="orch-badges"><span id="orch-run-status" class="orch-badge status-idle">Idle</span><span id="orch-socket-status" class="orch-badge socket-disconnected">Socket: disconnected</span></div></div>' +
                        '<div class="orch-progress-wrap"><div id="orch-progress-fill" class="orch-progress-fill"></div></div>' +
                        '<div class="orch-kpis">' +
                            '<div class="orch-kpi"><span>Session</span><b id="orch-kpi-session">-</b></div>' +
                            '<div class="orch-kpi"><span>Run</span><b id="orch-kpi-run">-</b></div>' +
                            '<div class="orch-kpi"><span>Progress</span><b id="orch-kpi-progress">0/0</b></div>' +
                            '<div class="orch-kpi"><span>Elapsed</span><b id="orch-kpi-elapsed">00:00</b></div>' +
                        '</div>' +
                        '<div id="orch-agent-flow" class="orch-agent-flow"></div>' +
                        '<div id="orch-live-hint" class="orch-live-hint">Waiting for run...</div>' +
                    '</div>' +
                '</div>' +
                '<div class="orch-bottom">' +
                    '<div class="orch-card"><div class="orch-card-title">Timeline</div><div id="orch-timeline" class="orch-timeline-stream"></div></div>' +
                    '<div class="orch-card"><div class="orch-card-title">Final Output</div><div id="orch-result" class="orch-result"></div></div>' +
                '</div>' +
            '</div>';

        _bind();
        _loadDraft();
        _loadMeta();
        _ensureSocket();
        _refreshFromSession();
    }

    function renderEmbedded(container, options) {
        options = options || {};
        options.embedded = true;
        render(container, options);
    }

    function setSessionContext(sessionId) {
        _sessionOverride = String(sessionId || '').trim();
        _state.sessionId = _sessionOverride;
        _setText('orch-kpi-session', _short(_state.sessionId, 10) || '-');
        _refreshFromSession();
    }

    function refreshSession() {
        _refreshFromSession();
    }

    function _normOptions(options) {
        return {
            embedded: !!options.embedded,
            getSessionId: typeof options.getSessionId === 'function' ? options.getSessionId : null,
            ensureSession: typeof options.ensureSession === 'function' ? options.ensureSession : null,
            onSessionBound: typeof options.onSessionBound === 'function' ? options.onSessionBound : null,
        };
    }

    function _bind() {
        _on('orch-run-btn', 'click', _run);
        _on('orch-add-agent', 'click', function() {
            _agents.push(_newAgent());
            _renderAgents();
            _saveDraft();
        });
        _on('orch-clear-btn', 'click', _clearView);
        _on('orch-goal', 'input', _onGoalInput);
        _on('orch-mode', 'change', _saveDraft);
        _on('orch-rounds', 'change', _saveDraft);
        _on('orch-apply', 'change', _saveDraft);
    }

    var _recTimer = null;
    function _onGoalInput() {
        _saveDraft();
        clearTimeout(_recTimer);
        var goal = (_val('orch-goal') || '').trim();
        if (goal.length < 10) return _showRecommend(null);
        _recTimer = setTimeout(function() {
            NexusAPI.post('/api/orchestrator/recommend', { goal: goal }).then(_showRecommend).catch(function() {});
        }, 450);
    }

    function _showRecommend(rec) {
        var box = _el('orch-recommend');
        if (!box) return;
        if (!rec || !rec.mode) {
            box.style.display = 'none';
            box.innerHTML = '';
            return;
        }
        box.innerHTML = '<span class="orch-rec-mode">Recommended: <b>' + _esc(rec.mode) + '</b></span><span class="orch-rec-reason">' + _esc(rec.reason || '') + '</span><button id="orch-rec-apply" class="orch-rec-apply">Apply</button>';
        box.style.display = 'flex';
        _on('orch-rec-apply', 'click', function() {
            var mode = _el('orch-mode');
            if (mode) mode.value = rec.mode;
            _saveDraft();
            _showRecommend(null);
        });
    }

    function _loadMeta() {
        Promise.all([NexusAPI.get('/api/orchestrator/roles'), NexusAPI.get('/api/orchestrator/templates')])
            .then(function(res) {
                _roles = (res[0] && res[0].roles) || [];
                _templates = (res[1] && res[1].templates) || [];
                if (!_agents.length) _agents = _defaults();
                _renderAgents();
                _renderFlow();
            })
            .catch(function() {
                if (!_agents.length) _agents = _defaults();
                _renderAgents();
                _renderFlow();
            });
    }

    function _defaults() {
        if (_templates.length >= 3) return [_tpl(_templates[0]), _tpl(_templates[2]), _tpl(_templates[3] || _templates[1])];
        return [
            { id: _id(), name: 'Planner', backend: 'provider_api', role: 'planner', provider: '', model: '', system_prompt: '' },
            { id: _id(), name: 'Claude Worker', backend: 'claude_code_cli', role: 'builder', provider: '', model: '', system_prompt: '' },
            { id: _id(), name: 'Codex Worker', backend: 'codex_cli', role: 'builder', provider: '', model: '', system_prompt: '' },
        ];
    }

    function _tpl(t) {
        return { id: _id(), name: t.name || 'Agent', backend: t.backend || 'provider_api', role: t.role || 'analyst', provider: t.provider || '', model: t.model || '', system_prompt: '' };
    }
    function _newAgent() { return _templates.length ? _tpl(_templates[0]) : { id: _id(), name: 'Agent', backend: 'provider_api', role: 'analyst', provider: '', model: '', system_prompt: '' }; }

    function _renderAgents() {
        var wrap = _el('orch-agents');
        if (!wrap) return;
        wrap.innerHTML = '';
        _agents.forEach(function(a, i) {
            var r = document.createElement('div');
            r.className = 'orch-agent';
            r.innerHTML =
                '<div class="orch-agent-top"><input class="crud-input orch-agent-name" data-k="name" value="' + _esc(a.name) + '" /><button class="crud-btn-cancel orch-remove">Remove</button></div>' +
                '<div class="orch-agent-grid"><select class="crud-input" data-k="backend">' + _opt('provider_api', 'Provider API', a.backend) + _opt('claude_code_cli', 'Claude CLI', a.backend) + _opt('codex_cli', 'Codex CLI', a.backend) + '</select><select class="crud-input" data-k="role">' + _roleOpts(a.role) + '</select><input class="crud-input" data-k="provider" placeholder="provider (optional)" value="' + _esc(a.provider || '') + '" /><input class="crud-input" data-k="model" placeholder="model (optional)" value="' + _esc(a.model || '') + '" /></div>' +
                '<textarea class="crud-input orch-system" data-k="system_prompt" placeholder="extra system prompt (optional)">' + _esc(a.system_prompt || '') + '</textarea>';
            wrap.appendChild(r);
            r.querySelectorAll('[data-k]').forEach(function(input) {
                var sync = function() { _agents[i][this.dataset.k] = this.value; _saveDraft(); _renderFlow(); };
                input.addEventListener('input', sync);
                input.addEventListener('change', sync);
            });
            r.querySelector('.orch-remove').addEventListener('click', function() { _agents.splice(i, 1); _renderAgents(); _renderFlow(); _saveDraft(); });
        });
    }

    function _roleOpts(cur) {
        var src = _roles.length ? _roles : [{ id: 'analyst' }, { id: 'planner' }, { id: 'builder' }, { id: 'reviewer' }];
        return src.map(function(r) { return _opt(r.id, r.id, cur); }).join('');
    }

    function _renderFlow() {
        var el = _el('orch-agent-flow');
        if (!el) return;
        el.innerHTML = '';
        _agents.forEach(function(a, i) {
            var st = _state.doneAgents[a.id] ? 'done' : (_state.activeAgent === a.id ? 'running' : 'pending');
            var node = document.createElement('div');
            node.className = 'orch-flow-node orch-flow-' + st;
            node.innerHTML = '<span class="orch-flow-index">' + (i + 1) + '</span><span class="orch-flow-name">' + _esc(a.name || ('Agent ' + (i + 1))) + '</span><span class="orch-flow-role">' + _esc(a.role || 'worker') + '</span>';
            el.appendChild(node);
        });
    }

    async function _run() {
        if (_running) return;
        var goal = (_val('orch-goal') || '').trim();
        if (!goal) return _timeline({ type: 'error', message: 'Goal is required' });
        if (!_agents.length) return _timeline({ type: 'error', message: 'Add at least one agent' });
        var sessionId = await _resolveSession(true);
        _state.sessionId = sessionId || '';
        _setText('orch-kpi-session', _short(_state.sessionId, 10) || '-');
        _setRunning(true);
        _ensureSocket();
        var opened = await _waitSocket(2500);
        if (!opened || !_ws || _ws.readyState !== WebSocket.OPEN) {
            _setRunning(false);
            return _timeline({ type: 'error', message: 'Socket is not connected' });
        }
        _resetRun();
        _state.status = 'starting';
        _badge('starting');
        _hint('Submitting run...');
        var payload = {
            type: 'run',
            session_id: sessionId || null,
            mode: _val('orch-mode') || 'task_chain',
            goal: goal,
            max_rounds: _rounds(),
            apply_changes: !!_checked('orch-apply'),
            agents: _agents.map(function(a) { return { id: a.id || _id(), name: a.name || 'Agent', backend: a.backend || 'provider_api', role: a.role || 'analyst', provider: a.provider || '', model: a.model || '', system_prompt: a.system_prompt || '' }; }),
        };
        _saveDraft();
        _ws.send(JSON.stringify(payload));
    }

    function _ensureSocket() {
        if (_ws && (_ws.readyState === WebSocket.OPEN || _ws.readyState === WebSocket.CONNECTING)) return;
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        var token = NexusAPI.getToken ? NexusAPI.getToken() : '';
        _ws = new WebSocket(proto + '//' + location.host + '/ws/orchestrator' + (token ? ('?token=' + encodeURIComponent(token)) : ''));
        _socket = 'connecting'; _socketBadge();
        _ws.onopen = function() { _socket = 'connected'; _socketBadge(); _timeline({ type: 'socket', message: 'Socket connected' }); };
        _ws.onerror = function() { _socket = 'error'; _socketBadge(); };
        _ws.onclose = function() { _socket = 'disconnected'; _socketBadge(); if (_running) _setRunning(false); setTimeout(_ensureSocket, 1200); };
        _ws.onmessage = function(e) { try { _event(JSON.parse(e.data)); } catch (x) {} };
    }

    function _event(m) {
        var t = m.type || '';
        if (t === 'run_accepted') { _state.runId = m.run_id || _state.runId; _state.status = 'accepted'; _badge('accepted'); _kpis(); return _timeline(m); }
        if (t === 'run_started') {
            _state.runId = m.run_id || _state.runId;
            _state.status = 'running';
            _state.mode = m.mode || '';
            _state.stepsDone = 0;
            _state.stepsTotal = _expectSteps(m.mode, m.agents, m.max_rounds);
            _state.startedAt = Date.now();
            _state.doneAgents = {};
            _state.activeAgent = '';
            _badge('running');
            _kpis();
            _startTick();
            _hint('Run in progress...');
            return _timeline(m);
        }
        if (t === 'step_started') {
            if (typeof m.total === 'number' && m.total > 0) _state.stepsTotal = m.total;
            _state.activeAgent = m.agent_id || '';
            _kpis();
            _renderFlow();
            _hint('Running: ' + (m.agent_name || 'Agent'));
            return _timeline(m);
        }
        if (t === 'step_done') {
            if (typeof m.total === 'number' && m.total > 0) _state.stepsTotal = m.total;
            _state.stepsDone += 1;
            if (m.agent_id) _state.doneAgents[m.agent_id] = true;
            _state.activeAgent = '';
            _progress(m.progress_pct);
            _renderFlow();
            return _timeline(m);
        }
        if (t === 'execution_started') {
            _hint('Executing changes in workspace...');
            return _timeline(m);
        }
        if (t === 'execution_done') {
            _hint('Execution step completed');
            return _timeline(m);
        }
        if (t === 'round_started' || t === 'round_done' || t === 'synthesis_started' || t === 'synthesis_done') return _timeline(m);
        if (t === 'run_done') {
            _state.status = 'completed';
            _state.stepsDone = m.steps_count || _state.stepsDone;
            _state.stepsTotal = m.steps_count || _state.stepsTotal;
            _progress(100);
            _badge('completed');
            _setRunning(false);
            _hint('Completed');
            _result(m.final_output || '');
            return _timeline(m);
        }
        if (t === 'error') {
            _state.status = 'failed';
            _badge('failed');
            _hint('Failed: ' + (m.message || 'unknown error'));
            _setRunning(false);
            return _timeline(m);
        }
        _timeline(m);
    }

    function _timeline(e) {
        var wrap = _el('orch-timeline');
        if (!wrap) return;
        var d = document.createElement('div');
        d.className = 'orch-event orch-event-' + _safeClass(e.type || 'event');
        d.innerHTML = '<div class="orch-event-title">' + _esc(_title(e)) + '</div><div class="orch-event-detail">' + _esc(_detail(e)) + '</div><div class="orch-event-time">' + _time() + '</div>';
        wrap.appendChild(d);
        wrap.scrollTop = wrap.scrollHeight;
    }

    function _title(e) {
        var t = e.type || '';
        if (t === 'socket') return e.message || 'Socket';
        if (t === 'run_accepted') return 'Run accepted';
        if (t === 'run_started') return 'Run started (' + (e.mode || 'unknown') + (e.apply_changes ? ', execute' : ', plan-only') + ')';
        if (t === 'step_started') return 'Worker started: ' + (e.agent_name || 'Agent');
        if (t === 'step_done') return 'Worker done: ' + (e.agent_name || 'Agent');
        if (t === 'round_started') return 'Round ' + (e.round || '?') + ' started';
        if (t === 'round_done') return 'Round ' + (e.round || '?') + (e.complete ? ' complete' : ' done');
        if (t === 'synthesis_started') return 'Synthesis started';
        if (t === 'synthesis_done') return 'Synthesis done';
        if (t === 'execution_started') return 'Execution started: ' + (e.agent_name || 'Executor');
        if (t === 'execution_done') return 'Execution finished: ' + (e.agent_name || 'Executor');
        if (t === 'run_done') return 'Run completed';
        if (t === 'error') return 'Error';
        return t || 'event';
    }
    function _detail(e) {
        if (e.type === 'step_started') return (e.role || 'worker') + ' via ' + (e.backend || '?');
        if (e.type === 'step_done') return _short(e.preview || '', 160);
        if (e.type === 'run_done') return 'steps: ' + (e.steps_count || 0);
        if (e.type === 'execution_done') return _short(e.preview || '', 160);
        if (e.type === 'error') return e.message || '';
        return '';
    }

    function _badge(status) {
        var el = _el('orch-run-status'); if (!el) return;
        el.className = 'orch-badge status-' + status;
        el.textContent = ({ idle: 'Idle', starting: 'Starting', accepted: 'Accepted', running: 'Running', completed: 'Completed', failed: 'Failed' }[status]) || status;
    }
    function _socketBadge() { var el = _el('orch-socket-status'); if (!el) return; el.className = 'orch-badge socket-' + _socket; el.textContent = 'Socket: ' + _socket; }
    function _progress(pct) {
        var total = _state.stepsTotal || 0;
        var val = (typeof pct === 'number') ? Math.max(0, Math.min(100, pct)) : (total ? Math.round((_state.stepsDone / total) * 100) : 0);
        var fill = _el('orch-progress-fill'); if (fill) fill.style.width = val + '%';
        _setText('orch-kpi-progress', _state.stepsDone + '/' + (total || '?'));
        _setText('orch-kpi-run', _short(_state.runId, 8) || '-');
    }

    function _kpis() { _progress(); _setText('orch-kpi-session', _short(_state.sessionId, 10) || '-'); _setText('orch-kpi-run', _short(_state.runId, 8) || '-'); }
    function _hint(text) { _setText('orch-live-hint', text || ''); }
    function _result(text) { var r = _el('orch-result'); if (!r) return; r.innerHTML = text ? ('<pre>' + _esc(text) + '</pre>') : '<div class="orch-result-empty">No output yet.</div>'; }
    function _setRunning(on) { _running = !!on; var b = _el('orch-run-btn'); if (b) { b.disabled = _running; b.textContent = _running ? 'Running...' : 'Run'; } if (!_running) _stopTick(); }
    function _expectSteps(mode, agents, rounds) { if (mode === 'agentic_loop') return Math.max(1, parseInt(rounds || 1, 10)) * 3; return Math.max(1, parseInt(agents || 0, 10)); }
    function _rounds() { var n = parseInt(_val('orch-rounds') || '3', 10); if (!Number.isFinite(n)) n = 3; return Math.max(1, Math.min(10, n)); }
    function _resetRun() {
        _state.runId = ''; _state.status = 'idle'; _state.mode = ''; _state.stepsDone = 0; _state.stepsTotal = 0; _state.startedAt = 0; _state.doneAgents = {}; _state.activeAgent = '';
        var t = _el('orch-timeline'); if (t) t.innerHTML = '';
        _result('');
        _progress(0);
        _setText('orch-kpi-elapsed', '00:00');
        _renderFlow();
    }
    function _clearView() { _resetRun(); _badge('idle'); _hint('Waiting for run...'); }

    function _startTick() {
        _stopTick();
        _tick = setInterval(function() {
            if (!_state.startedAt) return;
            var sec = Math.max(0, Math.floor((Date.now() - _state.startedAt) / 1000));
            _setText('orch-kpi-elapsed', String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0'));
        }, 500);
    }
    function _stopTick() { if (_tick) { clearInterval(_tick); _tick = null; } }

    async function _resolveSession(create) {
        var sid = _sessionOverride || '';
        if (!sid && _opts.getSessionId) { try { sid = String(_opts.getSessionId() || '').trim(); } catch (e) {} }
        if (!sid && create && _opts.ensureSession) {
            try {
                sid = String((await _opts.ensureSession()) || '').trim();
                _sessionOverride = sid;
                if (_opts.onSessionBound && sid) _opts.onSessionBound(sid);
            } catch (e2) {}
        }
        return sid;
    }

    function _waitSocket(timeoutMs) {
        return new Promise(function(resolve) {
            if (_ws && _ws.readyState === WebSocket.OPEN) return resolve(true);
            var end = Date.now() + (timeoutMs || 2000);
            (function spin() {
                if (_ws && _ws.readyState === WebSocket.OPEN) return resolve(true);
                if (Date.now() >= end) return resolve(false);
                setTimeout(spin, 60);
            })();
        });
    }

    async function _refreshFromSession() {
        var sid = await _resolveSession(false);
        _state.sessionId = sid || '';
        _setText('orch-kpi-session', _short(_state.sessionId, 10) || '-');
        if (!sid) return;
        NexusAPI.get('/api/orchestrator/latest?session_id=' + encodeURIComponent(sid))
            .then(function(data) {
                if (!data || !data.run) return;
                _resetRun();
                _state.runId = data.run.id || '';
                _state.status = data.run.status || 'idle';
                _state.stepsTotal = data.run.steps_count || _expectSteps(data.run.mode, (data.run.agents || []).length, data.run.max_rounds);
                _badge(_state.status === 'running' ? 'running' : _state.status);
                var evs = data.events || [];
                for (var i = 0; i < evs.length; i++) _event(evs[i].payload || {});
                if (data.run.final_output) _result(data.run.final_output);
                if (_state.status === 'running') { _setRunning(true); _hint('Restored running session'); } else { _setRunning(false); }
            })
            .catch(function() {});
    }

    function _loadDraft() {
        try {
            var raw = localStorage.getItem('nexus_orchestrator_draft');
            if (!raw) return;
            var d = JSON.parse(raw);
            if (d.goal != null) _setVal('orch-goal', d.goal);
            if (d.mode != null) _setVal('orch-mode', d.mode);
            if (d.rounds != null) _setVal('orch-rounds', d.rounds);
            if (d.apply_changes != null) _setChecked('orch-apply', !!d.apply_changes);
            if (Array.isArray(d.agents) && d.agents.length) _agents = d.agents;
        } catch (e) {}
    }
    function _saveDraft() {
        try {
            localStorage.setItem('nexus_orchestrator_draft', JSON.stringify({
                goal: _val('orch-goal') || '',
                mode: _val('orch-mode') || 'task_chain',
                rounds: _val('orch-rounds') || '3',
                apply_changes: _checked('orch-apply'),
                agents: _agents,
            }));
        } catch (e) {}
    }

    function _on(id, ev, fn) { var node = _el(id); if (node) node.addEventListener(ev, fn); }
    function _el(id) { return document.getElementById(id); }
    function _val(id) { var n = _el(id); return n ? n.value : ''; }
    function _checked(id) { var n = _el(id); return !!(n && n.checked); }
    function _setVal(id, v) { var n = _el(id); if (n) n.value = v; }
    function _setChecked(id, v) { var n = _el(id); if (n) n.checked = !!v; }
    function _setText(id, t) { var n = _el(id); if (n) n.textContent = t; }
    function _opt(v, l, c) { var s = String(v) === String(c) ? ' selected' : ''; return '<option value="' + _esc(v) + '"' + s + '>' + _esc(l) + '</option>'; }
    function _esc(s) { return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'); }
    function _short(s, n) { s = String(s || ''); return s.length > n ? s.slice(0, n) : s; }
    function _safeClass(s) { return String(s || 'event').replace(/[^a-zA-Z0-9_-]/g, '_'); }
    function _id() { return 'a_' + Math.random().toString(36).slice(2, 10); }
    function _time() { return new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit', second: '2-digit' }); }

    return { render: render, renderEmbedded: renderEmbedded, setSessionContext: setSessionContext, refreshSession: refreshSession };
})();
