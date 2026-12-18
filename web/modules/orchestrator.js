/** @module orchestrator | Multi-agent orchestrator UI with WebSocket
 * @screen hub
 * @api /api/orchestrator/*
 * @deps nx-utils, nx-api */
window.NexusOrchestrator = (function() {
    'use strict';

    var _ws = null;
    var _socket = 'disconnected';
    var _roles = [];
    var _templates = [];
    var _agents = [];
    var _running = false;
    var _decomposing = false;
    var _opts = {};
    var _sessionOverride = '';
    var _tick = null;
    var _reconnectTimer = null;
    var _reconnectDelayMs = 200;
    var _syncRunInFlight = false;
    var _processItems = {}; // agent_id -> DOM element in process list
    var _agentOutputLines = {}; // agent_id -> lines array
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
        agentMeta: {},
        totalInputTokens: 0,
        totalOutputTokens: 0,
        eta_s: null,
        stepTimes: [],
        lastReportText: '',
        lastReportStatus: '',
    };

    var _L = {
        title: 'Мульти-Агентный Оркестратор',
        goalPlaceholder: 'Опишите задачу для агентов... (Ctrl+Enter — запуск, Ctrl+D — декомпозиция)',
        run: '▶ Запуск',
        running: '⏳ Выполняется...',
        cancel: '⏹ Стоп',
        clear: 'Очистить',
        smartDecompose: '🧠 Декомпозиция',
        decomposing: '🔄 Анализирую...',
        copyOutput: '📋 Копировать',
        copied: 'Скопировано!',
        copyFailed: 'Не удалось',
        exportMd: '📄 Экспорт',
        goalRequired: 'Укажите цель',
        addOneAgent: 'Добавьте хотя бы одного агента',
        socketNotConnected: 'Сокет не подключён',
        submitting: 'Отправка запуска...',
        runInProgress: 'Выполнение...',
        completed: 'Завершено',
        cancelled: 'Отменено',
        restoredSession: 'Восстановлена активная сессия',
        noOutput: 'Результат ещё не получен.',
        waitingForRun: 'Ожидание запуска...',
        agents: 'Агенты',
        process: 'Процесс',
        result: 'Результат',
        modeNames: {
            task_chain: 'Цепочка задач',
            pipeline: 'Конвейер',
            orchestration: 'Оркестрация',
            agentic_loop: 'Агентный цикл',
        },
        statuses: {
            idle: 'Ожидание',
            starting: 'Запуск',
            accepted: 'Принято',
            running: 'Работает',
            completed: 'Завершено',
            failed: 'Ошибка',
            cancelled: 'Отменено',
        },
    };

    function render(container, options) {
        _opts = _normOptions(options || {});
        container.innerHTML =
            '<div class="orch-page' + (_opts.embedded ? ' orch-embedded' : '') + '">' +
                '<h2 class="orch-title">' + _L.title + '</h2>' +

                // ── Goal + Actions ──
                '<div class="orch-goal-area">' +
                    '<textarea id="orch-goal" class="nx-textarea orch-goal-textarea" placeholder="' + NX.esc(_L.goalPlaceholder) + '" rows="3"></textarea>' +
                    '<div class="orch-actions">' +
                        '<button id="orch-decompose-btn" class="nx-btn">' + _L.smartDecompose + '</button>' +
                        '<button id="orch-run-btn" class="nx-btn nx-btn-primary">' + _L.run + '</button>' +
                        '<button id="orch-cancel-btn" class="nx-btn" style="display:none;border-color:rgba(255,91,91,0.4);color:#ff8f8f">' + _L.cancel + '</button>' +
                        '<button id="orch-clear-btn" class="nx-btn">' + _L.clear + '</button>' +
                    '</div>' +
                '</div>' +

                // ── Agents Section ──
                '<div class="orch-agents-section">' +
                    '<div class="orch-section-label">' + _L.agents + ' <span id="orch-agent-count" class="orch-agent-count-badge"></span>' +
                        ' <span id="orch-mode-badge" class="orch-mode-badge" style="display:none"></span>' +
                    '</div>' +
                    '<div id="orch-agents-scroll" class="orch-agents-scroll">' +
                        '<div id="orch-agents-cards" class="orch-agents-cards"></div>' +
                    '</div>' +
                '</div>' +

                // ── Progress ──
                '<div class="orch-progress-section" id="orch-progress-section" style="display:none">' +
                    '<div class="orch-progress-wrap">' +
                        '<div id="orch-progress-fill" class="orch-progress-fill"></div>' +
                    '</div>' +
                    '<div id="orch-progress-label" class="orch-progress-label-text"></div>' +
                '</div>' +

                // ── Process ──
                '<div class="orch-process-section" id="orch-process-section" style="display:none">' +
                    '<div class="orch-section-label">' + _L.process + '</div>' +
                    '<div id="orch-process-list" class="orch-process-list"></div>' +
                '</div>' +

                // ── Result ──
                '<div class="orch-result-section" id="orch-result-section" style="display:none">' +
                    '<div class="orch-section-label">' + _L.result + '</div>' +
                    '<div id="orch-result-content" class="orch-result-content"></div>' +
                    '<div class="orch-result-actions" id="orch-result-actions" style="display:none">' +
                        '<button id="orch-copy-btn" class="nx-btn">' + _L.copyOutput + '</button>' +
                        '<button id="orch-export-btn" class="nx-btn">' + _L.exportMd + '</button>' +
                    '</div>' +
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
        _on('orch-cancel-btn', 'click', _cancelRun);
        _on('orch-clear-btn', 'click', _clearView);
        _on('orch-decompose-btn', 'click', _smartDecompose);
        _on('orch-copy-btn', 'click', _copyOutput);
        _on('orch-export-btn', 'click', _exportMarkdown);
        _on('orch-goal', 'input', _onGoalResize);

        document.addEventListener('keydown', function(e) {
            if (!_el('orch-goal')) return;
            if (e.ctrlKey && e.key === 'Enter') { e.preventDefault(); _run(); }
            else if (e.ctrlKey && (e.key === 'd' || e.key === 'D')) { e.preventDefault(); _smartDecompose(); }
            else if (e.key === 'Escape' && _running) { e.preventDefault(); _cancelRun(); }
        });
    }

    function _onGoalResize() {
        var el = _el('orch-goal');
        if (!el) return;
        el.style.height = 'auto';
        el.style.height = Math.max(72, el.scrollHeight) + 'px';
        _saveDraft();
    }

    // ── Smart Decompose ──
    async function _smartDecompose() {
        if (_decomposing || _running) return;
        var goal = (_val('orch-goal') || '').trim();
        if (!goal) return;

        _decomposing = true;
        var btn = _el('orch-decompose-btn');
        if (btn) { btn.disabled = true; btn.textContent = _L.decomposing; }

        try {
            var clarify = await NexusAPI.post('/api/orchestrator/clarify', { goal: goal });
            if (clarify && clarify.needs_clarification && !clarify.proceed && Array.isArray(clarify.questions) && clarify.questions.length) {
                _addProcessMsg('ℹ️', 'Уточнение: ' + clarify.questions.slice(0, 2).map(function(q) {
                    return typeof q === 'string' ? q : (q.text || q.question || '');
                }).join('; '));
                return;
            }

            var res = await NexusAPI.post('/api/orchestrator/decompose', { goal: goal });
            if (!res || res.error) return;

            if (res.mode) {
                _state._decomposedMode = res.mode;
                var mb = _el('orch-mode-badge');
                if (mb) { mb.textContent = _L.modeNames[res.mode] || res.mode; mb.style.display = 'inline-block'; }
            }
            if (Array.isArray(res.agents) && res.agents.length) {
                _agents = res.agents.map(function(a) {
                    return {
                        id: a.id || _id(),
                        name: a.name || 'Агент',
                        backend: a.backend || 'provider_api',
                        role: a.role || 'analyst',
                        provider: a.provider || '',
                        model: a.model || '',
                        system_prompt: a.system_prompt || '',
                        depends_on: a.depends_on || [],
                        priority: a.priority || 3,
                    };
                });
                _updateAgentCards();
            }
            _saveDraft();
        } catch (e) {
            _addProcessMsg('❌', 'Ошибка декомпозиции: ' + (e.message || e));
        } finally {
            _decomposing = false;
            if (btn) { btn.disabled = false; btn.textContent = _L.smartDecompose; }
        }
    }

    // ── WebSocket ──
    function _ensureSocket() {
        if (_ws && (_ws.readyState === WebSocket.OPEN || _ws.readyState === WebSocket.CONNECTING)) return;
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        var token = NexusAPI.getToken ? NexusAPI.getToken() : '';
        _ws = new WebSocket(proto + '//' + location.host + '/ws/orchestrator' + (token ? ('?token=' + encodeURIComponent(token)) : ''));
        _socket = 'connecting';
        _ws.onopen = function() {
            _socket = 'connected';
            _reconnectDelayMs = 200;
            if (_reconnectTimer) { clearTimeout(_reconnectTimer); _reconnectTimer = null; }
            if (_state.runId) _syncRunFromBackend();
        };
        _ws.onerror = function() { _socket = 'error'; };
        _ws.onclose = function() { _socket = 'disconnected'; _scheduleSocketReconnect(); };
        _ws.onmessage = function(e) { try { _handleWsMessage(JSON.parse(e.data)); } catch (x) {} };
    }

    function _scheduleSocketReconnect() {
        if (_reconnectTimer) return;
        var delay = _reconnectDelayMs;
        _reconnectTimer = setTimeout(function() { _reconnectTimer = null; _ensureSocket(); }, delay);
        _reconnectDelayMs = Math.min(3000, Math.round(_reconnectDelayMs * 1.7));
    }

    function _handleWsMessage(m) {
        var t = m.type || '';

        if (t === 'run_accepted') {
            _state.runId = m.run_id || _state.runId;
            _state.status = 'accepted';
            return;
        }
        if (t === 'cancel_ack') return;

        if (t === 'cancelled') {
            _state.status = 'cancelled';
            _setRunning(false);
            _showResult(m.final_output || m.message || '', 'cancelled');
            _addProcessMsg('⏹', _L.cancelled);
            return;
        }

        if (t === 'run_started') {
            _state.runId = m.run_id || _state.runId;
            _state.status = 'running';
            _state.mode = m.mode || '';
            _state.stepsDone = 0;
            _state.doneAgents = {};
            _state.activeAgent = '';
            _state.agentMeta = {};
            _state.totalInputTokens = 0;
            _state.totalOutputTokens = 0;
            _state.eta_s = null;
            _state.stepTimes = [];
            _state.startedAt = Date.now();
            var agentCount = Array.isArray(m.agent_specs) ? m.agent_specs.length : (m.agents || 0);
            _state.stepsTotal = _expectSteps(m.mode, agentCount, m.max_rounds);
            if (Array.isArray(m.agent_specs) && m.agent_specs.length) _syncAgentsFromBackend(m.agent_specs);
            _startTick();
            _showSection('orch-process-section', true);
            _showSection('orch-progress-section', true);
            _updateProgress(0, _state.stepsTotal, 0);
            return;
        }

        if (t === 'layer_started' || t === 'layer_done') return;

        if (t === 'step_started') {
            if (typeof m.total === 'number' && m.total > 0) _state.stepsTotal = m.total;
            _state.activeAgent = m.agent_id || '';
            if (m.agent_id) {
                _state.agentMeta[m.agent_id] = _state.agentMeta[m.agent_id] || {};
                _state.agentMeta[m.agent_id].backend = m.backend || '';
                _state.agentMeta[m.agent_id].role = m.role || '';
                _state.agentMeta[m.agent_id].name = m.agent_name || '';
            }
            _updateAgentCards();
            _upsertProcessItem(m.agent_id || '', '⚡', m.agent_name || 'Агент', 'анализирует...', null, 'active');
            return;
        }

        if (t === 'agent_output') {
            _handleAgentOutput(m);
            return;
        }

        if (t === 'step_done') {
            if (typeof m.total === 'number' && m.total > 0) _state.stepsTotal = m.total;
            _state.stepsDone += 1;
            if (m.agent_id) {
                _state.doneAgents[m.agent_id] = true;
                _state.agentMeta[m.agent_id] = _state.agentMeta[m.agent_id] || {};
                _state.agentMeta[m.agent_id].input_tokens = m.input_tokens || 0;
                _state.agentMeta[m.agent_id].output_tokens = m.output_tokens || 0;
                _state.agentMeta[m.agent_id].elapsed_s = m.elapsed_s || 0;
            }
            _state.totalInputTokens += (m.input_tokens || 0);
            _state.totalOutputTokens += (m.output_tokens || 0);
            if (m.elapsed_s) _state.stepTimes.push(m.elapsed_s);
            if (m.eta_s != null) {
                _state.eta_s = m.eta_s;
            } else if (_state.stepTimes.length && _state.stepsDone < _state.stepsTotal) {
                var avg = _state.stepTimes.reduce(function(a, b) { return a + b; }, 0) / _state.stepTimes.length;
                _state.eta_s = Math.round(avg * (_state.stepsTotal - _state.stepsDone));
            }
            _state.activeAgent = '';
            var elapsed = m.elapsed_s ? m.elapsed_s + 'с' : null;
            var tokens = (m.output_tokens || m.input_tokens) ? NX.fmtTokens((m.output_tokens || 0) + (m.input_tokens || 0)) + ' tok' : null;
            var detail = [elapsed, tokens].filter(Boolean).join(', ');
            _upsertProcessItem(m.agent_id || '', '✅', m.agent_name || 'Агент', m.role || '', detail, 'done');
            _updateAgentCards();
            _updateProgress(_state.stepsDone, _state.stepsTotal, _elapsed());
            return;
        }

        if (t === 'round_started' || t === 'round_done') {
            if (t === 'round_done' && m.eta_s != null) _state.eta_s = m.eta_s;
            _addProcessMsg('🔄', 'Раунд ' + (m.round || '?') + (t === 'round_done' ? ' завершён' : ' начат'));
            return;
        }

        if (t === 'synthesis_started') { _addProcessMsg('🔬', 'Синтез начат...'); return; }
        if (t === 'synthesis_done') { _addProcessMsg('🔬', 'Синтез завершён'); return; }

        if (t === 'execution_started') { _addProcessMsg('🛠', 'Исполнение: ' + (m.agent_name || '')); return; }
        if (t === 'execution_done') { _addProcessMsg('🛠', 'Исполнение завершено'); return; }

        if (t === 'run_done') {
            _state.status = 'completed';
            _state.stepsDone = m.steps_count || _state.stepsDone;
            _state.stepsTotal = m.steps_count || _state.stepsTotal;
            _state.totalInputTokens = m.total_input_tokens || _state.totalInputTokens;
            _state.totalOutputTokens = m.total_output_tokens || _state.totalOutputTokens;
            _state.eta_s = null;
            _updateProgress(100, 100, _elapsed());
            _setRunning(false);
            _showResult(m.final_output || '', 'completed');
            _updateAgentCards();
            _playSound('complete');
            return;
        }

        if (t === 'error') {
            _state.status = 'failed';
            _setRunning(false);
            _showResult(m.final_output || m.message || '', 'failed');
            _addProcessMsg('❌', m.message || 'Ошибка');
            _updateAgentCards();
            _playSound('error');
            return;
        }
    }

    // ── Agent Output in Process Section ──
    function _handleAgentOutput(e) {
        var agentId = e.agent_id || '';
        var agentName = e.agent_name || 'Агент';
        var evtType = e.event_type || '';
        var data = e.data || '';
        if (!agentId) return;

        if (!_agentOutputLines[agentId]) _agentOutputLines[agentId] = [];
        var lines = _agentOutputLines[agentId];
        var MAX = 20;

        if (evtType === 'output_chunk') {
            lines.push(data.length > 150 ? data.substring(0, 150) + '…' : data);
        } else if (evtType === 'tool_use') {
            lines.push('🔧 ' + data);
        } else if (evtType === 'thinking') {
            lines.push('💭 ' + data.substring(0, 80) + (data.length > 80 ? '…' : ''));
        } else if (evtType === 'done') {
            _upsertProcessItem(agentId, '✅', agentName, '', null, 'done');
            return;
        } else if (evtType === 'error') {
            _upsertProcessItem(agentId, '❌', agentName, data, null, 'error');
            return;
        } else {
            return;
        }

        if (lines.length > MAX) lines.shift();

        // Update process item with latest output line
        var item = _processItems[agentId];
        if (item) {
            var detail = item.querySelector('.orch-process-detail');
            if (detail) detail.textContent = lines[lines.length - 1] || '';
        }
    }

    // ── Run ──
    async function _run() {
        if (_running) return;
        var goal = (_val('orch-goal') || '').trim();
        if (!goal) return;
        if (!_agents.length) return;

        var sessionId = await _resolveSession(true);
        _state.sessionId = sessionId || '';
        _setRunning(true);
        _ensureSocket();
        var opened = await _waitSocket(2500);
        if (!opened || !_ws || _ws.readyState !== WebSocket.OPEN) {
            _setRunning(false);
            _addProcessMsg('❌', _L.socketNotConnected);
            return;
        }
        _resetRun();
        _state.status = 'starting';
        _showSection('orch-process-section', true);
        _showSection('orch-progress-section', true);

        var payload = {
            type: 'run',
            session_id: sessionId || null,
            mode: _state._decomposedMode || 'task_chain',
            goal: goal,
            max_rounds: 3,
            apply_changes: false,
            agents: _agents.map(function(a) {
                return {
                    id: a.id || _id(),
                    name: a.name || 'Агент',
                    backend: a.backend || 'provider_api',
                    role: a.role || 'analyst',
                    provider: a.provider || '',
                    model: a.model || '',
                    system_prompt: a.system_prompt || '',
                    depends_on: a.depends_on || [],
                    priority: a.priority || 3,
                };
            }),
        };
        _saveDraft();
        _ws.send(JSON.stringify(payload));
    }

    function _cancelRun() {
        if (!_running || !_state.runId) return;
        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(JSON.stringify({ type: 'cancel', run_id: _state.runId }));
        }
    }

    // ── UI Updates ──
    function _updateAgentCards() {
        var wrap = _el('orch-agents-cards');
        if (!wrap) return;
        wrap.innerHTML = '';
        var count = _el('orch-agent-count');
        if (count) count.textContent = _agents.length ? '(' + _agents.length + ')' : '';

        _agents.forEach(function(a) {
            var st = _state.doneAgents[a.id] ? 'done' : (_state.activeAgent === a.id ? 'active' : 'pending');
            var backendIcon = a.backend === 'claude_code_cli' ? '🤖' : a.backend === 'codex_cli' ? '💻' : a.backend === 'cursor_cli' ? '🧭' : a.backend === 'github_cli' ? '🐙' : '⚡';
            var statusDot = st === 'done' ? 'orch-dot-done' : st === 'active' ? 'orch-dot-active' : 'orch-dot-idle';

            var card = document.createElement('div');
            card.className = 'orch-agent-card' + (st === 'active' ? ' orch-agent-active' : '') + (st === 'done' ? ' orch-agent-done' : '');
            card.innerHTML =
                '<div class="orch-agent-card-icon">' + backendIcon + '</div>' +
                '<div class="orch-agent-card-name">' + NX.esc(a.name || 'Агент') + '</div>' +
                '<div class="orch-agent-card-role">' + NX.esc(a.role || '') + '</div>' +
                '<span class="orch-agent-dot ' + statusDot + '"></span>';
            wrap.appendChild(card);
        });
    }

    function _updateProgress(done, total, elapsedSec) {
        var pct = total > 0 ? Math.max(0, Math.min(100, Math.round((done / total) * 100))) : (done === 100 ? 100 : 0);
        var fill = _el('orch-progress-fill');
        if (fill) fill.style.width = pct + '%';
        var label = _el('orch-progress-label');
        if (label) {
            var parts = [pct + '%'];
            if (elapsedSec > 0) parts.push(NX.fmtTime(elapsedSec));
            if (_state.eta_s) parts.push('ETA ~' + NX.fmtTime(_state.eta_s));
            label.textContent = parts.join(' · ');
        }
    }

    function _upsertProcessItem(agentId, icon, name, detail, meta, state) {
        var list = _el('orch-process-list');
        if (!list) return;
        var item = agentId ? _processItems[agentId] : null;
        if (!item) {
            item = document.createElement('div');
            item.className = 'orch-process-item';
            list.appendChild(item);
            if (agentId) _processItems[agentId] = item;
        }
        var stateClass = state === 'active' ? 'orch-item-active' : state === 'done' ? 'orch-item-done' : state === 'error' ? 'orch-item-error' : '';
        item.className = 'orch-process-item ' + stateClass;
        item.innerHTML =
            '<span class="orch-process-icon">' + icon + '</span>' +
            '<span class="orch-process-name">' + NX.esc(name) + '</span>' +
            (detail ? '<span class="orch-process-detail">' + NX.esc(detail) + '</span>' : '') +
            (meta ? '<span class="orch-process-meta">' + NX.esc(meta) + '</span>' : '');
        list.scrollTop = list.scrollHeight;
    }

    function _addProcessMsg(icon, text) {
        var list = _el('orch-process-list');
        if (!list) return;
        var item = document.createElement('div');
        item.className = 'orch-process-item';
        item.innerHTML = '<span class="orch-process-icon">' + icon + '</span><span class="orch-process-detail">' + NX.esc(text) + '</span>';
        list.appendChild(item);
        list.scrollTop = list.scrollHeight;
    }

    function _showResult(text, status) {
        var section = _el('orch-result-section');
        var content = _el('orch-result-content');
        var actions = _el('orch-result-actions');
        if (!content) return;

        _state.lastReportText = String(text || '');
        _state.lastReportStatus = String(status || '');

        if (text) {
            if (window.marked) {
                try {
                    var html = marked.parse(text);
                    if (window.DOMPurify) html = DOMPurify.sanitize(html);
                    content.innerHTML = '<div class="orch-result-md">' + html + '</div>';
                } catch (e) {
                    content.innerHTML = '<pre>' + NX.esc(text) + '</pre>';
                }
            } else {
                content.innerHTML = '<pre>' + NX.esc(text) + '</pre>';
            }
            if (section) section.style.display = '';
            if (actions) actions.style.display = 'flex';
        } else {
            content.innerHTML = '<div style="color:var(--text-muted);font-size:0.82rem">' + _L.noOutput + '</div>';
            if (actions) actions.style.display = 'none';
        }

        // Status border
        content.className = 'orch-result-content' +
            (status === 'completed' ? ' orch-result-success' : status === 'failed' ? ' orch-result-failed' : status === 'cancelled' ? ' orch-result-warning' : '');
    }

    function _showSection(id, show) {
        var el = _el(id);
        if (el) el.style.display = show ? '' : 'none';
    }

    // ── Copy / Export ──
    function _copyOutput() {
        var content = _el('orch-result-content');
        if (!content) return;
        var pre = content.querySelector('pre');
        var text = pre ? pre.textContent : content.textContent;
        if (!text || !text.trim()) return;
        _copyText(text).then(function(ok) {
            var btn = _el('orch-copy-btn');
            if (btn) {
                btn.textContent = ok ? _L.copied : _L.copyFailed;
                setTimeout(function() { btn.textContent = _L.copyOutput; }, 1800);
            }
        });
    }

    function _copyText(text) {
        if (navigator.clipboard && window.isSecureContext) {
            return navigator.clipboard.writeText(text).then(function() { return true; }).catch(function() { return _fallbackCopy(text); });
        }
        return Promise.resolve(_fallbackCopy(text));
    }

    function _fallbackCopy(text) {
        try {
            var area = document.createElement('textarea');
            area.value = text;
            area.setAttribute('readonly', '');
            area.style.position = 'fixed';
            area.style.opacity = '0';
            area.style.left = '-9999px';
            document.body.appendChild(area);
            area.select();
            area.setSelectionRange(0, area.value.length);
            var ok = document.execCommand('copy');
            document.body.removeChild(area);
            return !!ok;
        } catch (e) { return false; }
    }

    function _exportMarkdown() {
        var content = _el('orch-result-content');
        if (!content) return;
        var pre = content.querySelector('pre');
        var text = pre ? pre.textContent : content.textContent;
        if (!text || !text.trim()) return;
        var md = '# Результат оркестрации NEXUS\n\n';
        md += '**Режим:** ' + (_L.modeNames[_state.mode] || _state.mode || '—') + '\n';
        md += '**Агентов:** ' + _agents.length + '\n\n---\n\n' + text;
        var blob = new Blob([md], { type: 'text/markdown' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'nexus-orchestration-' + (_state.runId || 'result').slice(0, 8) + '.md';
        a.click();
        URL.revokeObjectURL(url);
    }

    // ── Load Meta ──
    function _loadMeta() {
        Promise.all([NexusAPI.get('/api/orchestrator/roles'), NexusAPI.get('/api/orchestrator/templates')])
            .then(function(res) {
                _roles = (res[0] && res[0].roles) || [];
                _templates = (res[1] && res[1].templates) || [];
                if (!_agents.length) _agents = _defaults();
                _updateAgentCards();
            })
            .catch(function() {
                if (!_agents.length) _agents = _defaults();
                _updateAgentCards();
            });
    }

    function _defaults() {
        if (_templates.length >= 3) return [_tpl(_templates[0]), _tpl(_templates[2]), _tpl(_templates[3] || _templates[1])];
        return [
            { id: _id(), name: 'Планировщик', backend: 'provider_api', role: 'planner', provider: '', model: '', system_prompt: '', depends_on: [], priority: 3 },
            { id: _id(), name: 'Разработчик', backend: 'claude_code_cli', role: 'builder', provider: '', model: '', system_prompt: '', depends_on: [0], priority: 3 },
            { id: _id(), name: 'Ревьюер', backend: 'provider_api', role: 'reviewer', provider: '', model: '', system_prompt: '', depends_on: [0], priority: 3 },
        ];
    }

    function _tpl(t) {
        return { id: _id(), name: t.name || 'Агент', backend: t.backend || 'provider_api', role: t.role || 'analyst', provider: t.provider || '', model: t.model || '', system_prompt: '', depends_on: [], priority: 3 };
    }

    // ── Sync ──
    function _syncAgentsFromBackend(specs) {
        if (!Array.isArray(specs) || !specs.length) return;
        _agents = specs.map(function(a, idx) {
            return {
                id: a.id || _id(),
                name: a.name || ('Агент ' + (idx + 1)),
                backend: a.backend || 'provider_api',
                role: a.role || 'analyst',
                provider: a.provider || '',
                model: a.model || '',
                system_prompt: a.system_prompt || '',
                depends_on: Array.isArray(a.depends_on) ? a.depends_on : [],
                priority: a.priority || 3,
            };
        });
        _updateAgentCards();
        _saveDraft();
    }

    async function _syncRunFromBackend() {
        if (_syncRunInFlight || !_state.runId) return;
        _syncRunInFlight = true;
        try {
            var res = await NexusAPI.get('/api/orchestrator/runs/' + encodeURIComponent(_state.runId) + '/events');
            if (!res || !res.run) return;
            var run = res.run;
            var status = String(run.status || '').toLowerCase();
            if (status === 'running') { _state.status = 'running'; if (!_running) _setRunning(true); return; }
            if (status === 'completed' && _state.status !== 'completed') {
                _handleWsMessage({ type: 'run_done', run_id: run.id || _state.runId, final_output: run.final_output || '', steps_count: run.steps_count || _state.stepsDone });
                return;
            }
            if (status === 'failed' && _state.status !== 'failed') {
                _handleWsMessage({ type: 'error', run_id: run.id, message: run.error_message || '', final_output: run.final_output || run.error_message || '' });
                return;
            }
            if (status === 'cancelled' && _state.status !== 'cancelled') {
                _handleWsMessage({ type: 'cancelled', run_id: run.id, final_output: run.final_output || run.error_message || '' });
            }
        } catch (e) {
        } finally {
            _syncRunInFlight = false;
        }
    }

    // ── State helpers ──
    function _setRunning(on) {
        _running = !!on;
        var b = _el('orch-run-btn');
        var c = _el('orch-cancel-btn');
        if (b) { b.disabled = _running; b.textContent = _running ? _L.running : _L.run; b.style.display = _running ? 'none' : ''; }
        if (c) { c.style.display = _running ? '' : 'none'; }
        var d = _el('orch-decompose-btn');
        if (d) d.disabled = _running;
        if (!_running) _stopTick();
    }

    function _resetRun() {
        _state.runId = ''; _state.status = 'idle'; _state.mode = ''; _state.stepsDone = 0; _state.stepsTotal = 0; _state.startedAt = 0;
        _state.doneAgents = {}; _state.activeAgent = ''; _state.agentMeta = {};
        _state.totalInputTokens = 0; _state.totalOutputTokens = 0; _state.eta_s = null; _state.stepTimes = [];
        _processItems = {};
        _agentOutputLines = {};
        var pl = _el('orch-process-list'); if (pl) pl.innerHTML = '';
        var pb = _el('orch-progress-fill'); if (pb) pb.style.width = '0%';
        var plabel = _el('orch-progress-label'); if (plabel) plabel.textContent = '';
        _showResult('', '');
        _showSection('orch-result-section', false);
    }

    function _clearView() {
        _resetRun();
        _showSection('orch-process-section', false);
        _showSection('orch-progress-section', false);
        _updateAgentCards();
    }

    function _elapsed() {
        if (!_state.startedAt) return 0;
        return Math.floor((Date.now() - _state.startedAt) / 1000);
    }

    function _startTick() {
        _stopTick();
        _tick = setInterval(function() {
            if (!_state.startedAt || !_running) return;
            _updateProgress(_state.stepsDone, _state.stepsTotal, _elapsed());
        }, 1000);
    }

    function _stopTick() { if (_tick) { clearInterval(_tick); _tick = null; } }

    function _expectSteps(mode, agents, rounds) {
        if (mode === 'agentic_loop') return Math.max(1, parseInt(rounds || 1, 10)) * 3;
        return Math.max(1, parseInt(agents || 0, 10));
    }

    // ── Session ──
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
        if (!sid) return;
        NexusAPI.get('/api/orchestrator/latest?session_id=' + encodeURIComponent(sid))
            .then(function(data) {
                if (!data || !data.run) return;
                _resetRun();
                _state.runId = data.run.id || '';
                _state.status = data.run.status || 'idle';
                _state.stepsTotal = data.run.steps_count || _expectSteps(data.run.mode, (data.run.agents || []).length, data.run.max_rounds);
                var latestOutput = data.run.final_output || data.run.error_message || '';
                if (latestOutput) {
                    _showSection('orch-result-section', true);
                    _showResult(latestOutput, data.run.status || _state.status);
                }
                if (_state.status === 'running') { _setRunning(true); }
            })
            .catch(function() {});
    }

    // ── Draft ──
    function _loadDraft() {
        try {
            var raw = localStorage.getItem('nexus_orchestrator_draft');
            if (!raw) return;
            var d = JSON.parse(raw);
            if (d.goal != null) _setVal('orch-goal', d.goal);
            if (d.mode != null) _state._decomposedMode = d.mode;
            if (Array.isArray(d.agents) && d.agents.length) _agents = d.agents;
        } catch (e) {}
    }

    function _saveDraft() {
        try {
            localStorage.setItem('nexus_orchestrator_draft', JSON.stringify({
                goal: _val('orch-goal') || '',
                mode: _state._decomposedMode || 'task_chain',
                agents: _agents,
            }));
        } catch (e) {}
    }

    // ── Sound ──
    function _playSound(type) {
        try {
            if (window.NexusSounds && typeof window.NexusSounds.play === 'function') {
                window.NexusSounds.play(type === 'complete' ? 'success' : 'error');
            }
        } catch (e) {}
    }

    // ── Utility ──
    function _on(id, ev, fn) { var node = _el(id); if (node) node.addEventListener(ev, fn); }
    function _el(id) { return document.getElementById(id); }
    function _val(id) { var n = _el(id); return n ? n.value : ''; }
    function _setVal(id, v) { var n = _el(id); if (n) n.value = v; }
    function _id() { return 'a_' + Math.random().toString(36).slice(2, 10); }

    return { render: render, renderEmbedded: renderEmbedded, setSessionContext: setSessionContext, refreshSession: refreshSession };
})();
