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
    var _eventFilter = 'all';  // all | steps | errors | rounds | layers
    var _historyFilter = 'all'; // all | completed | failed | cancelled | running
    var _dragIdx = -1;
    var _autoScroll = true;
    var _historyVisible = false;
    var _historyRunsCache = [];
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
        complexity: null,
        dag: null,
        totalInputTokens: 0,
        totalOutputTokens: 0,
        eta_s: null,
        stepTimes: [],
        nextCommands: [],
        lastReportText: '',
        lastReportStatus: '',
    };

    // ── Russian labels ──
    var _L = {
        title: 'Мульти-Агентный Оркестратор',
        control: 'Управление',
        goal: 'Цель',
        goalPlaceholder: 'Опишите задачу для агентов... (Ctrl+Enter — запуск, Ctrl+D — декомпозиция)',
        mode: 'Режим',
        rounds: 'Раунды',
        execToggle: 'Применять изменения кода в рабочем пространстве',
        agents: 'Агенты',
        addAgent: '+ Агент',
        run: '▶ Запустить',
        running: '⏳ Выполняется...',
        cancel: '⏹ Отменить',
        clear: 'Очистить',
        smartDecompose: '🧠 Умная декомпозиция',
        decomposing: '🔄 Анализирую...',
        liveTelemetry: 'Телеметрия (Live)',
        session: 'Сессия',
        runLabel: 'Запуск',
        progress: 'Прогресс',
        elapsed: 'Время',
        tokens: 'Токены',
        eta: 'ETA',
        complexity: 'Сложность',
        timeline: 'Хронология событий',
        finalOutput: 'Итоговый результат',
        waitingForRun: 'Ожидание запуска...',
        noOutput: 'Результат ещё не получен.',
        goalRequired: 'Укажите цель',
        addOneAgent: 'Добавьте хотя бы одного агента',
        socketNotConnected: 'Сокет не подключён',
        submitting: 'Отправка запуска...',
        runInProgress: 'Выполнение...',
        completed: 'Завершено',
        cancelled: 'Отменено',
        restoredSession: 'Восстановлена активная сессия',
        executingChanges: 'Применение изменений в рабочем пространстве...',
        executionDone: 'Шаг выполнения завершён',
        remove: '✕',
        moveUp: '↑',
        moveDown: '↓',
        providerOpt: 'провайдер (опц.)',
        modelOpt: 'модель (опц.)',
        systemPromptOpt: 'доп. системный промпт (опционально)',
        recommended: 'Рекомендуется',
        apply: 'Применить',
        copyOutput: 'Копировать',
        copied: 'Скопировано!',
        copyFailed: 'Не удалось скопировать',
        nextCommandsTitle: 'Следующие шаги',
        nextCommandsHint: 'Выберите одну из 3 команд, сгенерированных из итогового отчёта:',
        commandSent: 'Команда отправлена в чат',
        commandFilled: 'Команда подставлена в цель',

        autoFixRun: '\u0410\u0432\u0442\u043e-\u0438\u0441\u043f\u0440\u0430\u0432\u043b\u0435\u043d\u0438\u0435',
        autoFixReady: '\u041f\u043e\u0434\u0433\u043e\u0442\u043e\u0432\u043b\u0435\u043d \u0430\u0432\u0442\u043e-\u0440\u0435\u043c\u043e\u043d\u0442\u043d\u044b\u0439 \u0437\u0430\u043f\u0443\u0441\u043a',
        autoFixMissing: '\u041d\u0435\u0442 \u0438\u0442\u043e\u0433\u043e\u0432\u043e\u0433\u043e \u043e\u0442\u0447\u0435\u0442\u0430 \u0434\u043b\u044f \u0430\u0432\u0442\u043e-\u0438\u0441\u043f\u0440\u0430\u0432\u043b\u0435\u043d\u0438\u044f',
        historyFilterAll: '\u0412\u0441\u0435',
        historyFilterCompleted: '\u0423\u0441\u043f\u0435\u0448\u043d\u044b\u0435',
        historyFilterFailed: '\u041e\u0448\u0438\u0431\u043a\u0438',
        historyFilterCancelled: '\u041e\u0442\u043c\u0435\u043d\u0451\u043d\u043d\u044b\u0435',
        historyFilterRunning: '\u0410\u043a\u0442\u0438\u0432\u043d\u044b\u0435',
        filterAll: 'Все',
        filterSteps: 'Шаги',
        filterErrors: 'Ошибки',
        filterRounds: 'Раунды',
        filterLayers: 'Слои',
        expandDetail: 'Подробнее',
        collapseDetail: 'Свернуть',
        history: '📋 История',
        hideHistory: 'Скрыть историю',
        noHistory: 'Нет предыдущих запусков',
        exportMd: '📄 Экспорт MD',
        autoScrollOn: '📜 Авто-прокрутка: вкл',
        autoScrollOff: '📜 Авто-прокрутка: выкл',
        shortcutsHint: 'Ctrl+Enter — запуск · Ctrl+D — декомпозиция · Ctrl+L — очистить · Esc — отмена',
        // Mode names
        modeNames: {
            task_chain: 'Цепочка задач',
            pipeline: 'Конвейер',
            orchestration: 'Оркестрация',
            agentic_loop: 'Агентный цикл',
        },
        // Mode descriptions
        modeDesc: {
            task_chain: 'Последовательная передача вывода каждого агента следующему (с учётом зависимостей)',
            pipeline: 'Каждая стадия видит результаты зависимых агентов целиком',
            orchestration: 'Параллельная работа агентов по DAG-слоям с финальным синтезом',
            agentic_loop: 'Итеративный цикл: Планировщик → Исполнитель → Критик',
        },
        // Status badges
        statuses: {
            idle: 'Ожидание',
            starting: 'Запуск',
            accepted: 'Принято',
            running: 'Работает',
            completed: 'Завершено',
            failed: 'Ошибка',
            cancelled: 'Отменено',
        },
        // Timeline event titles
        eventTitles: {
            socket: 'Сокет подключён',
            run_accepted: 'Запуск принят',
            run_done: 'Выполнение завершено',
            synthesis_started: 'Синтез начат',
            synthesis_done: 'Синтез завершён',
            error: 'Ошибка',
            cancelled: 'Отменено',
        },
        // Tooltips
        tips: {
            goal: 'Опишите задачу максимально подробно. AI проанализирует цель и подберёт оптимальных агентов.',
            mode: 'Цепочка — последовательно с зависимостями. Конвейер — стадии с контекстом зависимостей. Оркестрация — DAG-параллельно. Агентный цикл — итеративно до идеала.',
            rounds: 'Максимальное количество итераций для агентного цикла (Планировщик → Исполнитель → Критик).',
            execToggle: 'Если включено — один из агентов применит изменения к файлам в рабочей директории проекта.',
            addAgent: 'Добавить нового агента вручную. Каждый агент может использовать разный бэкенд и роль.',
            smartDecompose: 'AI проанализирует вашу цель и автоматически создаст оптимальный набор агентов, выберет режим и настроит параметры.',
            run: 'Запустить оркестрацию с текущими настройками (Ctrl+Enter).',
            cancel: 'Отменить текущую оркестрацию (Esc).',
            clear: 'Очистить результаты и сбросить состояние (Ctrl+L).',
            agentBackend: 'Provider API — быстрые LLM через API. Claude CLI — Claude с доступом к файлам. Codex CLI — Codex в песочнице.',
            agentRole: 'Роль определяет системный промпт и поведение агента.',
            telemetry: 'Отображение в реальном времени: какой агент работает, какую модель использует, прогресс, токены, время.',
            dragReorder: 'Перетащите для изменения порядка агентов',
            history: 'Показать историю предыдущих запусков оркестрации.',
        },
    };

    function render(container, options) {
        _opts = _normOptions(options || {});
        container.innerHTML =
            '<div class="orch-page ' + (_opts.embedded ? 'orch-embedded' : '') + '">' +
                '<h2 class="section-title">' + _L.title + '</h2>' +
                '<div class="orch-shortcuts-bar">' + _L.shortcutsHint + '</div>' +
                '<div class="orch-layout-v2">' +
                    // ── Col 1: Control + Timeline ──
                    '<div class="orch-col-left">' +
                        '<div class="orch-card">' +
                            '<div class="orch-card-title">' + _L.control + '</div>' +
                            '<label class="orch-label" title="' + _esc(_L.tips.goal) + '">' + _L.goal + ' <span class="orch-tip-icon">?</span></label>' +
                            '<textarea id="orch-goal" class="crud-input orch-goal" placeholder="' + _esc(_L.goalPlaceholder) + '" title="' + _esc(_L.tips.goal) + '"></textarea>' +
                            '<div id="orch-complexity-bar" class="orch-complexity-bar" style="display:none"></div>' +
                            '<div id="orch-recommend" class="orch-recommend" style="display:none"></div>' +
                            '<div id="orch-decompose-result" class="orch-decompose-result" style="display:none"></div>' +
                            '<div class="orch-inline-fields">' +
                                '<div><label class="orch-label" title="' + _esc(_L.tips.mode) + '">' + _L.mode + ' <span class="orch-tip-icon">?</span></label><select id="orch-mode" class="crud-input" title="' + _esc(_L.tips.mode) + '">' + _modeOptions() + '</select></div>' +
                                '<div><label class="orch-label" title="' + _esc(_L.tips.rounds) + '">' + _L.rounds + ' <span class="orch-tip-icon">?</span></label><input id="orch-rounds" class="crud-input" type="number" min="1" max="10" value="3" title="' + _esc(_L.tips.rounds) + '" /></div>' +
                            '</div>' +
                            '<label class="orch-exec-toggle" title="' + _esc(_L.tips.execToggle) + '"><input id="orch-apply" type="checkbox" checked /> ' + _L.execToggle + '</label>' +
                            '<div class="orch-card-subtitle">' + _L.agents + ' <span id="orch-agent-count" class="orch-agent-count"></span></div>' +
                            '<div id="orch-agents" class="orch-agents"></div>' +
                            '<div class="orch-actions">' +
                                '<button id="orch-add-agent" class="crud-btn-cancel" title="' + _esc(_L.tips.addAgent) + '">' + _L.addAgent + '</button>' +
                                '<button id="orch-decompose-btn" class="crud-btn-submit orch-btn-decompose" title="' + _esc(_L.tips.smartDecompose) + '">' + _L.smartDecompose + '</button>' +
                                '<button id="orch-run-btn" class="crud-btn-submit orch-btn-run" title="' + _esc(_L.tips.run) + '">' + _L.run + '</button>' +
                                '<button id="orch-cancel-btn" class="crud-btn-cancel orch-btn-cancel" title="' + _esc(_L.tips.cancel) + '" style="display:none">' + _L.cancel + '</button>' +
                                '<button id="orch-clear-btn" class="crud-btn-cancel" title="' + _esc(_L.tips.clear) + '">' + _L.clear + '</button>' +
                                '<button id="orch-history-btn" class="crud-btn-cancel orch-btn-history" title="' + _esc(_L.tips.history) + '">' + _L.history + '</button>' +
                                '<button id="orch-settings-btn" class="crud-btn-cancel" title="Настройки автодекомпозиции">⚙</button>' +
                            '</div>' +
                            // ── Settings Panel (collapsed) ──
                            '<div id="orch-settings-panel" class="orch-settings-panel" style="display:none">' +
                                '<div class="orch-card-subtitle">Настройки автодекомпозиции</div>' +
                                '<div class="orch-settings-grid">' +
                                    '<label class="orch-setting-row"><input type="checkbox" id="orch-set-enabled" checked /> Автодекомпозиция</label>' +
                                    '<label class="orch-setting-row"><input type="checkbox" id="orch-set-questions" checked /> Уточняющие вопросы</label>' +
                                    '<label class="orch-setting-row"><input type="checkbox" id="orch-set-light" checked /> Предпочитать лёгкие модели</label>' +
                                    '<div class="orch-setting-row"><span>Макс. агентов</span><input type="number" id="orch-set-max-agents" class="crud-input" min="1" max="8" value="4" style="width:60px" /></div>' +
                                    '<div class="orch-setting-row"><span>Порог простоты (1-5)</span><input type="number" id="orch-set-threshold" class="crud-input" min="1" max="5" value="3" style="width:60px" /></div>' +
                                    '<div class="orch-setting-row"><span>Макс. раундов</span><input type="number" id="orch-set-max-rounds" class="crud-input" min="1" max="10" value="3" style="width:60px" /></div>' +
                                '</div>' +
                                '<button id="orch-settings-save" class="crud-btn-submit" style="margin-top:8px">Сохранить</button>' +
                            '</div>' +
                        '</div>' +
                        // ── Timeline (in left column) ──
                        '<div class="orch-card">' +
                            '<div class="orch-timeline-header">' +
                                '<div class="orch-card-title">' + _L.timeline + '</div>' +
                                '<div class="orch-timeline-controls">' +
                                    '<div class="orch-event-filters">' +
                                        '<button class="orch-filter-btn orch-filter-active" data-filter="all">' + _L.filterAll + '</button>' +
                                        '<button class="orch-filter-btn" data-filter="steps">' + _L.filterSteps + '</button>' +
                                        '<button class="orch-filter-btn" data-filter="errors">' + _L.filterErrors + '</button>' +
                                        '<button class="orch-filter-btn" data-filter="rounds">' + _L.filterRounds + '</button>' +
                                        '<button class="orch-filter-btn" data-filter="layers">' + _L.filterLayers + '</button>' +
                                    '</div>' +
                                    '<button id="orch-autoscroll-btn" class="orch-filter-btn orch-filter-active" title="Авто-прокрутка">' + _L.autoScrollOn + '</button>' +
                                '</div>' +
                            '</div>' +
                            '<div id="orch-timeline" class="orch-timeline-stream"></div>' +
                        '</div>' +
                    '</div>' +
                    // ── Col 2: Live Telemetry with SVG Graph ──
                    '<div class="orch-col-center">' +
                        '<div class="orch-card orch-telemetry-card">' +
                            '<div class="orch-live-top"><div class="orch-card-title" title="' + _esc(_L.tips.telemetry) + '">' + _L.liveTelemetry + '</div><div class="orch-badges"><span id="orch-run-status" class="orch-badge status-idle">' + _L.statuses.idle + '</span><span id="orch-socket-status" class="orch-badge socket-disconnected">Сокет: отключён</span></div></div>' +
                            '<div class="orch-progress-wrap"><div id="orch-progress-fill" class="orch-progress-fill"></div><span id="orch-progress-label" class="orch-progress-label"></span></div>' +
                            '<div class="orch-kpis">' +
                                '<div class="orch-kpi"><span>' + _L.session + '</span><b id="orch-kpi-session">-</b></div>' +
                                '<div class="orch-kpi"><span>' + _L.runLabel + '</span><b id="orch-kpi-run">-</b></div>' +
                                '<div class="orch-kpi"><span>' + _L.progress + '</span><b id="orch-kpi-progress">0/0</b></div>' +
                                '<div class="orch-kpi"><span>' + _L.elapsed + '</span><b id="orch-kpi-elapsed">00:00</b></div>' +
                                '<div class="orch-kpi"><span>' + _L.tokens + '</span><b id="orch-kpi-tokens">0</b></div>' +
                                '<div class="orch-kpi"><span>' + _L.eta + '</span><b id="orch-kpi-eta">—</b></div>' +
                            '</div>' +
                            '<div id="orch-graph-container" class="orch-graph-container">' +
                                '<div id="orch-graph-nodes" class="orch-graph-nodes"></div>' +
                                '<svg id="orch-graph-svg" class="orch-graph-svg"></svg>' +
                            '</div>' +
                            '<div id="orch-live-hint" class="orch-live-hint">' + _L.waitingForRun + '</div>' +
                        '</div>' +
                    '</div>' +
                    // ── Col 3: Final Result ──
                    '<div class="orch-col-right">' +
                        '<div class="orch-card orch-result-card">' +
                            '<div class="orch-result-header">' +
                                '<div class="orch-card-title">' + _L.finalOutput + '</div>' +
                                '<div class="orch-result-actions">' +
                                    '<button id="orch-autofix-btn" class="orch-copy-btn orch-autofix-btn" title="' + _esc(_L.autoFixRun) + '" style="display:none">' + _L.autoFixRun + '</button>' +
                                    '<button id="orch-export-btn" class="orch-copy-btn" title="Экспорт в Markdown" style="display:none">' + _L.exportMd + '</button>' +
                                    '<button id="orch-copy-btn" class="orch-copy-btn" title="' + _esc(_L.copyOutput) + '" style="display:none">' + _L.copyOutput + '</button>' +
                                '</div>' +
                            '</div>' +
                            '<div id="orch-result-status-border" class="orch-result-status-border"></div>' +
                            '<div id="orch-result" class="orch-result"></div>' +
                            '<div id="orch-next-actions" class="orch-next-actions" style="display:none"></div>' +
                        '</div>' +
                    '</div>' +
                '</div>' +
                // ── History Panel (hidden by default, full width below grid) ──
                '<div id="orch-history-panel" class="orch-card orch-history-panel" style="display:none">' +
                    '<div class="orch-card-title">' + _L.history + '</div>' +
                    '<div id="orch-history-filters" class="orch-history-filters">' +
                        '<button class="orch-history-filter-btn orch-history-filter-active" data-history-filter="all">' + _L.historyFilterAll + '</button>' +
                        '<button class="orch-history-filter-btn" data-history-filter="completed">' + _L.historyFilterCompleted + '</button>' +
                        '<button class="orch-history-filter-btn" data-history-filter="failed">' + _L.historyFilterFailed + '</button>' +
                        '<button class="orch-history-filter-btn" data-history-filter="cancelled">' + _L.historyFilterCancelled + '</button>' +
                        '<button class="orch-history-filter-btn" data-history-filter="running">' + _L.historyFilterRunning + '</button>' +
                    '</div>' +
                    '<div id="orch-history-list" class="orch-history-list"></div>' +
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

    function _modeOptions() {
        var modes = ['task_chain', 'pipeline', 'orchestration', 'agentic_loop'];
        return modes.map(function(m) {
            return '<option value="' + _esc(m) + '" title="' + _esc(_L.modeDesc[m] || '') + '">' + _esc(_L.modeNames[m] || m) + '</option>';
        }).join('');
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
        _on('orch-add-agent', 'click', function() {
            _agents.push(_newAgent());
            _renderAgents();
            _saveDraft();
        });
        _on('orch-clear-btn', 'click', _clearView);
        _on('orch-goal', 'input', _onGoalInput);
        _on('orch-mode', 'change', function() { _saveDraft(); _scheduleFlowRender(); });
        _on('orch-rounds', 'change', _saveDraft);
        _on('orch-apply', 'change', _saveDraft);
        _on('orch-decompose-btn', 'click', _smartDecompose);
        _on('orch-copy-btn', 'click', _copyOutput);
        _on('orch-autofix-btn', 'click', _runAutoFix);
        _on('orch-export-btn', 'click', _exportMarkdown);
        _on('orch-history-btn', 'click', _toggleHistory);
        _on('orch-settings-btn', 'click', _toggleSettings);
        _on('orch-settings-save', 'click', _saveSettings);
        _loadSettings();
        _on('orch-next-actions', 'click', function(e) {
            var btn = e.target && e.target.closest ? e.target.closest('.orch-next-cmd-btn') : null;
            if (!btn) return;
            var idx = parseInt(btn.getAttribute('data-index') || '-1', 10);
            if (!Number.isFinite(idx) || idx < 0) return;
            _applyNextCommand(idx);
        });
        _on('orch-history-filters', 'click', function(e) {
            var btn = e.target && e.target.closest ? e.target.closest('.orch-history-filter-btn') : null;
            if (!btn) return;
            _historyFilter = btn.getAttribute('data-history-filter') || 'all';
            var parent = _el('orch-history-filters');
            if (parent) {
                var all = parent.querySelectorAll('.orch-history-filter-btn');
                all.forEach(function(b) { b.classList.remove('orch-history-filter-active'); });
            }
            btn.classList.add('orch-history-filter-active');
            _renderHistoryList(_historyRunsCache);
        });

        // ── Auto-scroll toggle ──
        _on('orch-autoscroll-btn', 'click', function() {
            _autoScroll = !_autoScroll;
            var btn = _el('orch-autoscroll-btn');
            if (btn) {
                btn.textContent = _autoScroll ? _L.autoScrollOn : _L.autoScrollOff;
                btn.classList.toggle('orch-filter-active', _autoScroll);
            }
        });

        // ── Event filter buttons ──
        var filterBtns = document.querySelectorAll('.orch-filter-btn:not(#orch-autoscroll-btn)');
        filterBtns.forEach(function(btn) {
            btn.addEventListener('click', function() {
                _eventFilter = this.dataset.filter || 'all';
                filterBtns.forEach(function(b) { b.classList.remove('orch-filter-active'); });
                this.classList.add('orch-filter-active');
                _applyTimelineFilter();
            });
        });

        // ── Keyboard shortcuts ──
        document.addEventListener('keydown', function(e) {
            if (!_el('orch-goal')) return;
            if (e.ctrlKey && e.key === 'Enter') {
                e.preventDefault();
                _run();
            } else if (e.ctrlKey && (e.key === 'd' || e.key === 'D')) {
                e.preventDefault();
                _smartDecompose();
            } else if (e.ctrlKey && (e.key === 'l' || e.key === 'L')) {
                e.preventDefault();
                _clearView();
            } else if (e.key === 'Escape' && _running) {
                e.preventDefault();
                _cancelRun();
            }
        });
    }

    // ── Cancel Running Orchestration ──
    function _cancelRun() {
        if (!_running || !_state.runId) return;
        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(JSON.stringify({ type: 'cancel', run_id: _state.runId }));
            _hint('⏹ Отправлен запрос на отмену...');
        }
    }

    // ── Smart Auto-Decomposition ──
    async function _smartDecompose() {
        if (_decomposing || _running) return;
        var goal = (_val('orch-goal') || '').trim();
        if (!goal) return _timeline({ type: 'error', message: _L.goalRequired });
        if (goal.length < 10) return _timeline({ type: 'error', message: 'Цель слишком короткая для анализа (минимум 10 символов)' });

        _decomposing = true;
        var btn = _el('orch-decompose-btn');
        if (btn) { btn.disabled = true; btn.textContent = _L.decomposing; }
        _hint('Предварительный анализ цели...');

        try {
            // Step 1: Check if clarification is needed
            var clarify = await NexusAPI.post('/api/orchestrator/clarify', { goal: goal });
            if (clarify && clarify.needs_clarification && !clarify.proceed && Array.isArray(clarify.questions) && clarify.questions.length) {
                _timeline({ type: 'info', message: 'Уточняющие вопросы: ' + clarify.questions.join('; ') });
                _hint('Рекомендуется уточнить цель. Вопросы показаны в таймлайне.');
                return; // finally block resets _decomposing and btn state
            }

            // Step 2: Decompose
            _hint('AI анализирует цель и подбирает оптимальных агентов...');
            var res = await NexusAPI.post('/api/orchestrator/decompose', { goal: goal });
            if (!res || res.error) {
                _timeline({ type: 'error', message: res ? res.error : 'Не удалось декомпозировать задачу' });
                return;
            }

            // Apply decomposition results
            if (res.mode) {
                var modeEl = _el('orch-mode');
                if (modeEl) modeEl.value = res.mode;
            }
            if (res.max_rounds) {
                var roundsEl = _el('orch-rounds');
                if (roundsEl) roundsEl.value = String(res.max_rounds);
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
                _renderAgents();
                _scheduleFlowRender();
            }

            // Store complexity info
            if (res.complexity) {
                _state.complexity = res.complexity;
                _showComplexityBar(res.complexity);
            }

            // Show decomposition reasoning
            _showDecomposeResult(res);
            _saveDraft();
            _hint('Декомпозиция завершена — агенты настроены!');
            _timeline({ type: 'decompose', message: 'Умная декомпозиция: ' + (res.reasoning || 'готово') });
        } catch (e) {
            _timeline({ type: 'error', message: 'Ошибка декомпозиции: ' + (e.message || e) });
        } finally {
            _decomposing = false;
            if (btn) { btn.disabled = false; btn.textContent = _L.smartDecompose; }
        }
    }

    // ── Complexity Bar ──
    function _showComplexityBar(c) {
        var bar = _el('orch-complexity-bar');
        if (!bar) return;
        if (!c || !c.score) { bar.style.display = 'none'; return; }
        var score = Math.max(1, Math.min(10, c.score));
        var pct = score * 10;
        var color = score <= 3 ? '#4cea7c' : score <= 6 ? '#ffc773' : '#ff5b5b';
        var factors = (c.factors || []).join(', ') || 'базовая';
        bar.innerHTML =
            '<div class="orch-complexity-label">' + _L.complexity + ': <b>' + score + '/10</b></div>' +
            '<div class="orch-complexity-track"><div class="orch-complexity-fill" style="width:' + pct + '%;background:' + color + '"></div></div>' +
            '<div class="orch-complexity-factors">' + _esc(factors) + '</div>';
        bar.style.display = 'block';
    }

    function _showDecomposeResult(res) {
        var box = _el('orch-decompose-result');
        if (!box) return;
        if (!res || !res.reasoning) { box.style.display = 'none'; box.innerHTML = ''; return; }
        var modeName = _L.modeNames[res.mode] || res.mode;
        var agentsList = (res.agents || []).map(function(a, i) {
            var depStr = '';
            if (a.depends_on && a.depends_on.length) {
                depStr = ' → зависит от #' + a.depends_on.map(function(d) { return d + 1; }).join(', #');
            }
            var prioStr = a.priority ? ' ★' + a.priority : '';
            return '<span class="orch-decompose-agent">' +
                '<span class="orch-decompose-agent-num">#' + (i + 1) + '</span> ' +
                _esc(a.name) +
                ' <small>(' + _esc(a.role) + ' / ' + _esc(a.backend) + depStr + prioStr + ')</small></span>';
        }).join('');
        box.innerHTML =
            '<div class="orch-decompose-header">🧠 Результат автодекомпозиции</div>' +
            '<div class="orch-decompose-reasoning">' + _esc(res.reasoning) + '</div>' +
            '<div class="orch-decompose-meta">' +
                '<span class="orch-decompose-mode">Режим: <b>' + _esc(modeName) + '</b></span>' +
                (res.max_rounds ? ' <span class="orch-decompose-rounds">Раунды: <b>' + res.max_rounds + '</b></span>' : '') +
                (res.llm_complexity ? ' <span class="orch-decompose-complexity">LLM-сложность: <b>' + res.llm_complexity + '/10</b></span>' : '') +
            '</div>' +
            '<div class="orch-decompose-agents-list">' + agentsList + '</div>';
        box.style.display = 'block';
    }

    var _recTimer = null;
    var _complexityTimer = null;
    function _onGoalInput() {
        _saveDraft();
        clearTimeout(_recTimer);
        clearTimeout(_complexityTimer);
        var goal = (_val('orch-goal') || '').trim();
        if (goal.length < 10) {
            _showRecommend(null);
            _showComplexityBar(null);
            return;
        }
        _recTimer = setTimeout(function() {
            NexusAPI.post('/api/orchestrator/recommend', { goal: goal }).then(_showRecommend).catch(function() {});
        }, 450);
        _complexityTimer = setTimeout(function() {
            NexusAPI.post('/api/orchestrator/complexity', { goal: goal }).then(function(c) {
                _state.complexity = c;
                _showComplexityBar(c);
            }).catch(function() {});
        }, 600);
    }

    function _showRecommend(rec) {
        var box = _el('orch-recommend');
        if (!box) return;
        if (!rec || !rec.mode) {
            box.style.display = 'none';
            box.innerHTML = '';
            return;
        }
        var modeName = _L.modeNames[rec.mode] || rec.mode;
        box.innerHTML =
            '<span class="orch-rec-emoji">' + (rec.emoji || '💡') + '</span>' +
            '<span class="orch-rec-mode">' + _L.recommended + ': <b>' + _esc(modeName) + '</b></span>' +
            '<span class="orch-rec-reason">' + _esc(rec.reason || '') + '</span>' +
            '<button id="orch-rec-apply" class="orch-rec-apply">' + _L.apply + '</button>';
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
                _scheduleFlowRender();
            })
            .catch(function() {
                if (!_agents.length) _agents = _defaults();
                _renderAgents();
                _scheduleFlowRender();
            });
    }

    function _defaults() {
        if (_templates.length >= 3) return [_tpl(_templates[0]), _tpl(_templates[2]), _tpl(_templates[3] || _templates[1])];
        return [
            { id: _id(), name: 'Планировщик', backend: 'provider_api', role: 'planner', provider: '', model: '', system_prompt: '', depends_on: [], priority: 3 },
            { id: _id(), name: 'Разработчик Claude', backend: 'claude_code_cli', role: 'builder', provider: '', model: '', system_prompt: '', depends_on: [0], priority: 3 },
            { id: _id(), name: 'Исполнитель Codex', backend: 'codex_cli', role: 'builder', provider: '', model: '', system_prompt: '', depends_on: [0], priority: 3 },
        ];
    }

    function _tpl(t) {
        return { id: _id(), name: t.name || 'Агент', backend: t.backend || 'provider_api', role: t.role || 'analyst', provider: t.provider || '', model: t.model || '', system_prompt: '', depends_on: [], priority: 3 };
    }
    function _newAgent() { return _templates.length ? _tpl(_templates[0]) : { id: _id(), name: 'Агент', backend: 'provider_api', role: 'analyst', provider: '', model: '', system_prompt: '', depends_on: [], priority: 3 }; }

    // ── Agent Cards with drag-n-drop reorder ──
    function _renderAgents() {
        var wrap = _el('orch-agents');
        if (!wrap) return;
        wrap.innerHTML = '';
        _setText('orch-agent-count', '(' + _agents.length + ')');
        _agents.forEach(function(a, i) {
            var r = document.createElement('div');
            r.className = 'orch-agent';
            r.draggable = true;
            r.dataset.idx = String(i);
            // Live status indicator
            var statusClass = _state.doneAgents[a.id] ? 'orch-agent-done' : (_state.activeAgent === a.id ? 'orch-agent-active' : '');
            if (statusClass) r.classList.add(statusClass);
            var priorityStars = '';
            for (var p = 0; p < 5; p++) {
                priorityStars += '<span class="orch-priority-star' + (p < (a.priority || 3) ? ' active' : '') + '" data-p="' + (p + 1) + '">★</span>';
            }
            // Dependencies display
            var depsHtml = '';
            if (a.depends_on && a.depends_on.length) {
                depsHtml = '<div class="orch-agent-deps">зависит от: ' + a.depends_on.map(function(d) { return '#' + (d + 1); }).join(', ') + '</div>';
            }
            // Token count display (if available from meta)
            var meta = _state.agentMeta[a.id] || {};
            var tokenHtml = '';
            if (meta.input_tokens || meta.output_tokens) {
                tokenHtml = '<div class="orch-agent-tokens">🔤 ' + _esc(_tokenText(meta.input_tokens || 0, meta.output_tokens || 0, a.backend, { compact: true })) + '</div>';
            }
            r.innerHTML =
                '<div class="orch-agent-top">' +
                    '<span class="orch-agent-drag" title="' + _esc(_L.tips.dragReorder) + '">⠿</span>' +
                    '<input class="crud-input orch-agent-name" data-k="name" value="' + _esc(a.name) + '" />' +
                    '<div class="orch-agent-prio" title="Приоритет">' + priorityStars + '</div>' +
                    '<div class="orch-agent-btns">' +
                        '<button class="orch-move-btn orch-move-up" title="' + _esc(_L.moveUp) + '"' + (i === 0 ? ' disabled' : '') + '>' + _L.moveUp + '</button>' +
                        '<button class="orch-move-btn orch-move-down" title="' + _esc(_L.moveDown) + '"' + (i === _agents.length - 1 ? ' disabled' : '') + '>' + _L.moveDown + '</button>' +
                        '<button class="orch-remove-btn" title="Удалить">' + _L.remove + '</button>' +
                    '</div>' +
                '</div>' +
                '<div class="orch-agent-grid">' +
                    '<select class="crud-input" data-k="backend" title="' + _esc(_L.tips.agentBackend) + '">' + _opt('provider_api', 'Provider API', a.backend) + _opt('claude_code_cli', 'Claude CLI', a.backend) + _opt('codex_cli', 'Codex CLI', a.backend) + _opt('cursor_cli', 'Cursor CLI', a.backend) + '</select>' +
                    '<select class="crud-input" data-k="role" title="' + _esc(_L.tips.agentRole) + '">' + _roleOpts(a.role) + '</select>' +
                    '<input class="crud-input" data-k="provider" placeholder="' + _esc(_L.providerOpt) + '" value="' + _esc(a.provider || '') + '" />' +
                    '<input class="crud-input" data-k="model" placeholder="' + _esc(_L.modelOpt) + '" value="' + _esc(a.model || '') + '" />' +
                '</div>' +
                depsHtml + tokenHtml +
                '<textarea class="crud-input orch-system" data-k="system_prompt" placeholder="' + _esc(_L.systemPromptOpt) + '">' + _esc(a.system_prompt || '') + '</textarea>';
            wrap.appendChild(r);

            // Sync data-k inputs
            r.querySelectorAll('[data-k]').forEach(function(input) {
                var sync = function() { _agents[i][this.dataset.k] = this.value; _saveDraft(); _scheduleFlowRender(); };
                input.addEventListener('input', sync);
                input.addEventListener('change', sync);
            });
            // Priority stars
            r.querySelectorAll('.orch-priority-star').forEach(function(star) {
                star.addEventListener('click', function() {
                    _agents[i].priority = parseInt(this.dataset.p, 10) || 3;
                    _renderAgents();
                    _saveDraft();
                });
            });
            // Move up/down
            r.querySelector('.orch-move-up').addEventListener('click', function() { _moveAgent(i, -1); });
            r.querySelector('.orch-move-down').addEventListener('click', function() { _moveAgent(i, 1); });
            // Remove
            r.querySelector('.orch-remove-btn').addEventListener('click', function() { _agents.splice(i, 1); _renderAgents(); _scheduleFlowRender(); _saveDraft(); });

            // Drag-n-drop
            r.addEventListener('dragstart', function(e) {
                _dragIdx = i;
                e.dataTransfer.effectAllowed = 'move';
                r.classList.add('orch-agent-dragging');
            });
            r.addEventListener('dragend', function() {
                _dragIdx = -1;
                r.classList.remove('orch-agent-dragging');
            });
            r.addEventListener('dragover', function(e) { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; });
            r.addEventListener('drop', function(e) {
                e.preventDefault();
                if (_dragIdx < 0 || _dragIdx === i) return;
                var moved = _agents.splice(_dragIdx, 1)[0];
                _agents.splice(i, 0, moved);
                _dragIdx = -1;
                _renderAgents();
                _scheduleFlowRender();
                _saveDraft();
            });
        });
    }

    function _moveAgent(idx, dir) {
        var newIdx = idx + dir;
        if (newIdx < 0 || newIdx >= _agents.length) return;
        var tmp = _agents[idx];
        _agents[idx] = _agents[newIdx];
        _agents[newIdx] = tmp;
        _renderAgents();
        _scheduleFlowRender();
        _saveDraft();
    }

    function _roleOpts(cur) {
        var src = _roles.length ? _roles : [{ id: 'analyst' }, { id: 'planner' }, { id: 'builder' }, { id: 'reviewer' }, { id: 'critic' }, { id: 'architect' }, { id: 'researcher' }];
        return src.map(function(r) { return _opt(r.id, r.id, cur); }).join('');
    }

    // ── SVG Graph Visualization ──
    var _flowRafId = null;
    function _scheduleFlowRender() {
        if (_flowRafId) return;
        _flowRafId = requestAnimationFrame(function() {
            _flowRafId = null;
            _renderFlow();
        });
    }

    var _resizeTimer = null;
    window.addEventListener('resize', function() {
        clearTimeout(_resizeTimer);
        _resizeTimer = setTimeout(function() {
            // Only redraw edges, nodes are already laid out by CSS
            var container = _el('orch-graph-container');
            var svgEl = _el('orch-graph-svg');
            if (container && svgEl && container.offsetWidth > 0) {
                svgEl.innerHTML = '';
                _drawGraphEdgesFromDOM(container, svgEl);
            }
        }, 200);
    });

    function _renderFlow() {
        var container = _el('orch-graph-container');
        if (!container) return;
        var nodesDiv = _el('orch-graph-nodes');
        var svgEl = _el('orch-graph-svg');
        if (!nodesDiv || !svgEl) return;
        nodesDiv.innerHTML = '';
        svgEl.innerHTML = '';

        if (!_agents.length) {
            nodesDiv.innerHTML = '<div class="orch-graph-empty">' + _L.waitingForRun + '</div>';
            return;
        }

        var mode = _val('orch-mode') || 'task_chain';
        var dag = _state.dag;
        var hasDAG = dag && dag.layers && dag.layers.length > 1;

        // 1. Build layer structure
        var layers;
        if (hasDAG) {
            layers = dag.layers.map(function(layerIdxs) {
                return layerIdxs.filter(function(idx) { return idx < _agents.length; });
            }).filter(function(l) { return l.length > 0; });
        } else {
            // Linear: each agent is its own layer
            layers = _agents.map(function(_, i) { return [i]; });
        }

        var hasSynthesis = mode === 'orchestration' && _agents.length > 1;

        // 2. Render HTML nodes layer by layer
        layers.forEach(function(layerIdxs) {
            var layerDiv = document.createElement('div');
            layerDiv.className = 'orch-graph-layer';
            if (layerIdxs.length > 1) layerDiv.classList.add('orch-graph-layer-parallel');
            layerIdxs.forEach(function(agentIdx) {
                layerDiv.appendChild(_createGraphNode(_agents[agentIdx], agentIdx));
            });
            nodesDiv.appendChild(layerDiv);
        });

        if (hasSynthesis) {
            var synthLayer = document.createElement('div');
            synthLayer.className = 'orch-graph-layer';
            synthLayer.appendChild(_createSynthesisNode());
            nodesDiv.appendChild(synthLayer);
        }

        // 3. Draw SVG edges after DOM layout
        requestAnimationFrame(function() {
            if (container.offsetWidth > 0) {
                _drawGraphEdges(container, svgEl, layers, hasSynthesis, mode);
            }
        });
    }

    function _createGraphNode(a, i) {
        var st = _state.doneAgents[a.id] ? 'done' : (_state.activeAgent === a.id ? 'active' : 'pending');
        var meta = _state.agentMeta[a.id] || {};
        var node = document.createElement('div');
        node.className = 'orch-graph-node orch-graph-node-' + st;
        node.setAttribute('data-agent-id', a.id || '');
        node.setAttribute('data-agent-idx', String(i));

        var statusIcon = st === 'done' ? '✅' : (st === 'active' ? '⚡' : '⏳');
        var backendIcon = a.backend === 'claude_code_cli' ? '🤖' : a.backend === 'codex_cli' ? '💻' : a.backend === 'cursor_cli' ? '🧭' : '⚡';

        var modelLine = '';
        if (meta.provider || meta.model) {
            modelLine = '<div class="orch-gn-model">' + _esc((meta.provider || '') + (meta.model ? ' / ' + meta.model : '')) + '</div>';
        }
        var tokenLine = '';
        if (meta.input_tokens || meta.output_tokens) {
            tokenLine = '<div class="orch-gn-tokens">' + _esc(_tokenText(meta.input_tokens || 0, meta.output_tokens || 0, a.backend, { compact: true })) + '</div>';
        }
        var timeLine = '';
        if (meta.elapsed_s) {
            timeLine = '<div class="orch-gn-time">' + meta.elapsed_s + 's</div>';
        }
        var mismatchLine = '';
        if (meta.model && a.model && meta.model !== a.model) {
            mismatchLine = '<div class="orch-gn-mismatch" title="Запрошено: ' + _esc(a.model) + ', фактически: ' + _esc(meta.model) + '">⚠ модель изменена</div>';
        }

        node.innerHTML =
            '<div class="orch-gn-header">' +
                '<span class="orch-gn-status">' + statusIcon + '</span>' +
                '<span class="orch-gn-icon">' + backendIcon + '</span>' +
                '<span class="orch-gn-idx">#' + (i + 1) + '</span>' +
            '</div>' +
            '<div class="orch-gn-name">' + _esc(a.name || ('Агент ' + (i + 1))) + '</div>' +
            '<div class="orch-gn-role">' + _esc(a.role || 'worker') + '</div>' +
            modelLine + tokenLine + timeLine + mismatchLine;
        return node;
    }

    function _createSynthesisNode() {
        var isSynthDone = _state.status === 'completed';
        var isSynthActive = _state.status === 'running' && Object.keys(_state.doneAgents).length >= _agents.length;
        var st = isSynthDone ? 'done' : (isSynthActive ? 'active' : 'pending');
        var node = document.createElement('div');
        node.className = 'orch-graph-node orch-graph-node-synthesis orch-graph-node-' + st;
        node.setAttribute('data-agent-id', 'synthesis');
        var statusIcon = isSynthDone ? '✅' : (isSynthActive ? '⚡' : '🔄');
        node.innerHTML =
            '<div class="orch-gn-header"><span class="orch-gn-status">' + statusIcon + '</span></div>' +
            '<div class="orch-gn-name">Синтез</div>' +
            '<div class="orch-gn-role">merge</div>';
        return node;
    }

    function _edgeStatus(fromIdx, toIdx) {
        var fromAgent = typeof fromIdx === 'number' ? _agents[fromIdx] : null;
        var toAgent = typeof toIdx === 'number' ? _agents[toIdx] : null;
        var fromDone = fromAgent ? !!_state.doneAgents[fromAgent.id] : false;
        var toDone = toAgent ? !!_state.doneAgents[toAgent.id] : false;
        var toActive = toAgent ? (_state.activeAgent === toAgent.id) : false;
        // Synthesis handling
        if (toIdx === 'synthesis') {
            if (_state.status === 'completed') return 'completed';
            if (fromDone) return 'active';
            return 'pending';
        }
        if (_state.status === 'failed') {
            if (fromDone) return 'error';
            return 'pending';
        }
        if (fromDone && toDone) return 'completed';
        if (fromDone && toActive) return 'active';
        return 'pending';
    }

    function _drawGraphEdges(container, svgEl, layers, hasSynthesis, mode) {
        var rect = container.getBoundingClientRect();
        if (rect.width < 1 || rect.height < 1) return;
        svgEl.setAttribute('width', String(rect.width));
        svgEl.setAttribute('height', String(rect.height));
        svgEl.setAttribute('viewBox', '0 0 ' + rect.width + ' ' + rect.height);

        // Create markers for arrow tips
        var defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
        var markerTypes = ['pending', 'active', 'completed', 'error'];
        var markerColors = {
            pending: 'rgba(255,255,255,0.15)',
            active: 'rgba(0,229,200,0.7)',
            completed: 'rgba(76,234,124,0.5)',
            error: 'rgba(255,91,91,0.5)'
        };
        markerTypes.forEach(function(mt) {
            var marker = document.createElementNS('http://www.w3.org/2000/svg', 'marker');
            marker.setAttribute('id', 'orch-arrow-' + mt);
            marker.setAttribute('viewBox', '0 0 10 10');
            marker.setAttribute('refX', '10');
            marker.setAttribute('refY', '5');
            marker.setAttribute('markerWidth', '6');
            marker.setAttribute('markerHeight', '6');
            marker.setAttribute('orient', 'auto-start-reverse');
            var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            path.setAttribute('d', 'M 0 0 L 10 5 L 0 10 z');
            path.setAttribute('fill', markerColors[mt]);
            marker.appendChild(path);
            defs.appendChild(marker);
        });
        svgEl.appendChild(defs);

        // Build edge list
        var edges = [];
        for (var l = 0; l < layers.length - 1; l++) {
            layers[l].forEach(function(fromIdx) {
                layers[l + 1].forEach(function(toIdx) {
                    edges.push({ from: fromIdx, to: toIdx });
                });
            });
        }
        if (hasSynthesis && layers.length > 0) {
            layers[layers.length - 1].forEach(function(fromIdx) {
                edges.push({ from: fromIdx, to: 'synthesis' });
            });
        }

        // Draw each edge
        edges.forEach(function(edge) {
            var fromNode = container.querySelector('[data-agent-idx="' + edge.from + '"]');
            var toNode = edge.to === 'synthesis'
                ? container.querySelector('[data-agent-id="synthesis"]')
                : container.querySelector('[data-agent-idx="' + edge.to + '"]');
            if (!fromNode || !toNode) return;

            var fromRect = fromNode.getBoundingClientRect();
            var toRect = toNode.getBoundingClientRect();
            var cRect = container.getBoundingClientRect();

            var x1 = fromRect.left + fromRect.width / 2 - cRect.left;
            var y1 = fromRect.bottom - cRect.top;
            var x2 = toRect.left + toRect.width / 2 - cRect.left;
            var y2 = toRect.top - cRect.top;

            var dy = Math.abs(y2 - y1);
            var cpY = Math.min(dy * 0.5, 30);
            var d = 'M ' + x1 + ' ' + y1 + ' C ' + x1 + ' ' + (y1 + cpY) + ', ' + x2 + ' ' + (y2 - cpY) + ', ' + x2 + ' ' + y2;

            var status = _edgeStatus(edge.from, edge.to);
            var path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            path.setAttribute('d', d);
            path.setAttribute('fill', 'none');
            path.setAttribute('marker-end', 'url(#orch-arrow-' + status + ')');
            path.classList.add('orch-edge', 'orch-edge-' + status);
            svgEl.appendChild(path);
        });
    }

    // Redraw edges without rebuilding nodes (for resize)
    function _drawGraphEdgesFromDOM(container, svgEl) {
        var mode = _val('orch-mode') || 'task_chain';
        var dag = _state.dag;
        var hasDAG = dag && dag.layers && dag.layers.length > 1;
        var layers;
        if (hasDAG) {
            layers = dag.layers.map(function(layerIdxs) {
                return layerIdxs.filter(function(idx) { return idx < _agents.length; });
            }).filter(function(l) { return l.length > 0; });
        } else {
            layers = _agents.map(function(_, i) { return [i]; });
        }
        var hasSynthesis = mode === 'orchestration' && _agents.length > 1;
        _drawGraphEdges(container, svgEl, layers, hasSynthesis, mode);
    }

    // ── Copy output to clipboard ──
    function _copyOutput() {
        var result = _el('orch-result');
        if (!result) return;
        var pre = result.querySelector('pre');
        var text = pre ? pre.textContent : result.textContent;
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
        if (!text || !text.trim()) return Promise.resolve(false);
        if (navigator.clipboard && window.isSecureContext) {
            return navigator.clipboard.writeText(text).then(function() {
                return true;
            }).catch(function() {
                return _fallbackCopy(text);
            });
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
        } catch (e) {
            return false;
        }
    }

    // ── Export as Markdown ──
    function _exportMarkdown() {
        var result = _el('orch-result');
        if (!result) return;
        var pre = result.querySelector('pre');
        var text = pre ? pre.textContent : result.textContent;
        if (!text || !text.trim()) return;

        var md = '# Результат оркестрации NEXUS\n\n';
        md += '**Режим:** ' + (_L.modeNames[_state.mode] || _state.mode || '—') + '\n';
        md += '**Агентов:** ' + _agents.length + '\n';
        md += '**Шагов:** ' + _state.stepsDone + '\n';
        md += '**Токенов:** ' + _fmtTokens(_state.totalInputTokens) + ' вход / ' + _fmtTokens(_state.totalOutputTokens) + ' выход\n\n';
        md += '---\n\n';
        md += text;

        var blob = new Blob([md], { type: 'text/markdown' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'nexus-orchestration-' + (_state.runId || 'result').slice(0, 8) + '.md';
        a.click();
        URL.revokeObjectURL(url);
    }

    // ── Run History ──
    function _toggleHistory() {
        _historyVisible = !_historyVisible;
        var panel = _el('orch-history-panel');
        var btn = _el('orch-history-btn');
        if (panel) panel.style.display = _historyVisible ? 'block' : 'none';
        if (btn) btn.textContent = _historyVisible ? _L.hideHistory : _L.history;
        if (_historyVisible) _loadHistory();
    }

    // ── Settings panel ──
    function _toggleSettings() {
        var panel = _el('orch-settings-panel');
        if (panel) panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
    }

    async function _loadSettings() {
        try {
            var res = await NexusAPI.get('/api/orchestrator/settings');
            var s = (res && res.settings) || {};
            var el;
            el = _el('orch-set-enabled');     if (el) el.checked = s.enabled !== false;
            el = _el('orch-set-questions');   if (el) el.checked = s.ask_questions !== false;
            el = _el('orch-set-light');       if (el) el.checked = s.prefer_light_models !== false;
            el = _el('orch-set-max-agents');  if (el) el.value = s.max_agents || 4;
            el = _el('orch-set-threshold');   if (el) el.value = s.simple_threshold || 3;
            el = _el('orch-set-max-rounds');  if (el) el.value = s.max_rounds || 3;
        } catch (e) { /* ignore */ }
    }

    async function _saveSettings() {
        var body = {
            enabled: (_el('orch-set-enabled') || {}).checked !== false,
            ask_questions: (_el('orch-set-questions') || {}).checked !== false,
            prefer_light_models: (_el('orch-set-light') || {}).checked !== false,
            max_agents: parseInt((_el('orch-set-max-agents') || {}).value) || 4,
            simple_threshold: parseInt((_el('orch-set-threshold') || {}).value) || 3,
            max_rounds: parseInt((_el('orch-set-max-rounds') || {}).value) || 3,
        };
        try {
            await NexusAPI.put('/api/orchestrator/settings', body);
            _hint('Настройки сохранены');
            _toggleSettings();
        } catch (e) {
            _timeline({ type: 'error', message: 'Ошибка сохранения настроек: ' + (e.message || e) });
        }
    }

    async function _loadHistory() {
        var list = _el('orch-history-list');
        if (!list) return;
        list.innerHTML = '<div style="color:var(--text-muted);font-size:0.78rem">Загрузка...</div>';
        try {
            var sid = await _resolveSession(false);
            var url = '/api/orchestrator/runs?limit=20';
            if (sid) url += '&session_id=' + encodeURIComponent(sid);
            var res = await NexusAPI.get(url);
            _historyRunsCache = (res && res.runs) || [];
            _renderHistoryList(_historyRunsCache);
        } catch (e) {
            list.innerHTML = '<div style="color:#ff8f8f;font-size:0.78rem">Ошибка загрузки: ' + _esc(e.message || e) + '</div>';
        }
    }

    function _renderHistoryList(runs) {
        var list = _el('orch-history-list');
        if (!list) return;
        var filtered = (runs || []).filter(_matchHistoryFilter);
        if (!filtered.length) {
            list.innerHTML = '<div style="color:var(--text-muted);font-size:0.78rem">' + _L.noHistory + '</div>';
            return;
        }
        list.innerHTML = '';
        filtered.forEach(function(run) {
            var row = document.createElement('div');
            row.className = 'orch-history-row';
            var status = run.status || 'idle';
            var statusCls = 'status-' + status;
            var modeName = _L.modeNames[run.mode] || run.mode || '?';
            var goalPreview = _short(run.goal || '', 80);
            var timeStr = run.created_at ? new Date(run.created_at).toLocaleString('ru-RU') : '—';
            row.innerHTML =
                '<div class="orch-history-main">' +
                    '<span class="orch-badge ' + statusCls + '" style="font-size:0.66rem">' + _esc(_L.statuses[status] || status) + '</span> ' +
                    '<span class="orch-history-mode">' + _esc(modeName) + '</span> ' +
                    '<span class="orch-history-goal">' + _esc(goalPreview) + '</span>' +
                '</div>' +
                '<div class="orch-history-meta">' +
                    '<span>' + timeStr + '</span>' +
                    '<span>Шагов: ' + (run.steps_count || 0) + '</span>' +
                    '<button class="orch-history-view-btn" data-run-id="' + _esc(run.id) + '">Загрузить</button>' +
                '</div>';
            list.appendChild(row);
            row.querySelector('.orch-history-view-btn').addEventListener('click', function() {
                _loadHistoryRun(this.dataset.runId);
            });
        });
    }

    function _matchHistoryFilter(run) {
        if (!run || _historyFilter === 'all') return true;
        var status = String(run.status || '').toLowerCase();
        return status === _historyFilter;
    }

    async function _loadHistoryRun(runId) {
        try {
            var res = await NexusAPI.get('/api/orchestrator/runs/' + encodeURIComponent(runId) + '/events');
            if (!res || !res.run) return;
            _resetRun();
            _state.runId = res.run.id || '';
            _state.status = res.run.status || 'idle';
            _state.mode = res.run.mode || '';
            _state.stepsTotal = res.run.steps_count || _expectSteps(res.run.mode, (res.run.agents || []).length, res.run.max_rounds);
            _badge(_state.status);
            var evs = res.events || [];
            for (var i = 0; i < evs.length; i++) _event(evs[i].payload || {});
            var historyOutput = res.run.final_output || res.run.error_message || '';
            if (historyOutput) _result(historyOutput, { status: res.run.status || _state.status });
            _setRunning(false);
            _hint('📋 Загружен запуск: ' + _short(runId, 8));
        } catch (e) {
            _timeline({ type: 'error', message: 'Ошибка загрузки запуска: ' + (e.message || e) });
        }
    }

    // ── Timeline event filter ──
    function _applyTimelineFilter() {
        var wrap = _el('orch-timeline');
        if (!wrap) return;
        var events = wrap.querySelectorAll('.orch-event');
        events.forEach(function(ev) {
            var show = true;
            if (_eventFilter === 'steps') {
                show = ev.classList.contains('orch-event-step_started') || ev.classList.contains('orch-event-step_done');
            } else if (_eventFilter === 'errors') {
                show = ev.classList.contains('orch-event-error') || ev.classList.contains('orch-event-cancelled');
            } else if (_eventFilter === 'rounds') {
                show = ev.classList.contains('orch-event-round_started') || ev.classList.contains('orch-event-round_done') ||
                       ev.classList.contains('orch-event-synthesis_started') || ev.classList.contains('orch-event-synthesis_done');
            } else if (_eventFilter === 'layers') {
                show = ev.classList.contains('orch-event-layer_started') || ev.classList.contains('orch-event-layer_done') ||
                       ev.classList.contains('orch-event-step_done');
            }
            ev.style.display = show ? '' : 'none';
        });
    }

    async function _run() {
        if (_running) return;
        var goal = (_val('orch-goal') || '').trim();
        if (!goal) return _timeline({ type: 'error', message: _L.goalRequired });
        if (!_agents.length) return _timeline({ type: 'error', message: _L.addOneAgent });
        var sessionId = await _resolveSession(true);
        _state.sessionId = sessionId || '';
        _setText('orch-kpi-session', _short(_state.sessionId, 10) || '-');
        _setRunning(true);
        _ensureSocket();
        var opened = await _waitSocket(2500);
        if (!opened || !_ws || _ws.readyState !== WebSocket.OPEN) {
            _setRunning(false);
            return _timeline({ type: 'error', message: _L.socketNotConnected });
        }
        _resetRun();
        _state.status = 'starting';
        _badge('starting');
        _hint(_L.submitting);
        var payload = {
            type: 'run',
            session_id: sessionId || null,
            mode: _val('orch-mode') || 'task_chain',
            goal: goal,
            max_rounds: _rounds(),
            apply_changes: !!_checked('orch-apply'),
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

    function _ensureSocket() {
        if (_ws && (_ws.readyState === WebSocket.OPEN || _ws.readyState === WebSocket.CONNECTING)) return;
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        var token = NexusAPI.getToken ? NexusAPI.getToken() : '';
        _ws = new WebSocket(proto + '//' + location.host + '/ws/orchestrator' + (token ? ('?token=' + encodeURIComponent(token)) : ''));
        _socket = 'connecting'; _socketBadge();
        _ws.onopen = function() { _socket = 'connected'; _socketBadge(); _timeline({ type: 'socket', message: 'Сокет подключён' }); };
        _ws.onerror = function() { _socket = 'error'; _socketBadge(); };
        _ws.onclose = function() { _socket = 'disconnected'; _socketBadge(); if (_running) _setRunning(false); setTimeout(_ensureSocket, 1200); };
        _ws.onmessage = function(e) { try { _event(JSON.parse(e.data)); } catch (x) {} };
    }

    function _event(m) {
        var t = m.type || '';
        if (t === 'run_accepted') { _state.runId = m.run_id || _state.runId; _state.status = 'accepted'; _badge('accepted'); _kpis(); return _timeline(m); }
        if (t === 'cancel_ack') {
            _timeline({ type: 'info', message: m.ok ? 'Запрос на отмену принят' : 'Не удалось отменить запуск' });
            return;
        }
        if (t === 'cancelled') {
            _state.status = 'cancelled';
            _badge('cancelled');
            _hint('⏹ ' + _L.cancelled);
            _setRunning(false);
            _result(m.final_output || m.message || '', { status: 'cancelled' });
            return _timeline(m);
        }
        if (t === 'run_started') {
            _state.runId = m.run_id || _state.runId;
            _state.status = 'running';
            _state.mode = m.mode || '';
            _state.stepsDone = 0;
            _state.stepsTotal = _expectSteps(m.mode, m.agents, m.max_rounds);
            _state.startedAt = Date.now();
            _state.doneAgents = {};
            _state.activeAgent = '';
            _state.agentMeta = {};
            _state.totalInputTokens = 0;
            _state.totalOutputTokens = 0;
            _state.eta_s = null;
            _state.stepTimes = [];
            // Store DAG info from backend
            if (m.dag) _state.dag = m.dag;
            _badge('running');
            _kpis();
            _startTick();
            _hint(_L.runInProgress);
            _scheduleFlowRender();
            return _timeline(m);
        }
        if (t === 'layer_started' || t === 'layer_done') {
            return _timeline(m);
        }
        if (t === 'step_started') {
            if (typeof m.total === 'number' && m.total > 0) _state.stepsTotal = m.total;
            _state.activeAgent = m.agent_id || '';
            if (m.agent_id) {
                _state.agentMeta[m.agent_id] = _state.agentMeta[m.agent_id] || {};
                _state.agentMeta[m.agent_id].backend = m.backend || '';
                _state.agentMeta[m.agent_id].role = m.role || '';
            }
            _kpis();
            _scheduleFlowRender();
            _renderAgents();
            _hint('⚡ Работает: ' + (m.agent_name || 'Агент') + ' (' + (m.role || 'worker') + ' / ' + _backendLabel(m.backend) + ')');
            return _timeline(m);
        }
        if (t === 'step_done') {
            if (typeof m.total === 'number' && m.total > 0) _state.stepsTotal = m.total;
            _state.stepsDone += 1;
            if (m.agent_id) _state.doneAgents[m.agent_id] = true;
            if (m.agent_id) {
                _state.agentMeta[m.agent_id] = _state.agentMeta[m.agent_id] || {};
                _state.agentMeta[m.agent_id].provider = m.provider || '';
                _state.agentMeta[m.agent_id].model = m.model || '';
                _state.agentMeta[m.agent_id].tools = m.tools || [];
                _state.agentMeta[m.agent_id].backend = m.backend || _state.agentMeta[m.agent_id].backend || '';
                _state.agentMeta[m.agent_id].input_tokens = m.input_tokens || 0;
                _state.agentMeta[m.agent_id].output_tokens = m.output_tokens || 0;
                _state.agentMeta[m.agent_id].elapsed_s = m.elapsed_s || 0;
                if (m.requested_model && m.model && m.requested_model !== m.model) {
                    _state.agentMeta[m.agent_id].mismatch = true;
                }
            }
            // Track tokens
            _state.totalInputTokens += (m.input_tokens || 0);
            _state.totalOutputTokens += (m.output_tokens || 0);
            // Track step times for ETA
            if (m.elapsed_s) _state.stepTimes.push(m.elapsed_s);
            // Update ETA
            if (m.eta_s != null) {
                _state.eta_s = m.eta_s;
            } else if (_state.stepTimes.length && _state.stepsDone < _state.stepsTotal) {
                var avg = _state.stepTimes.reduce(function(a, b) { return a + b; }, 0) / _state.stepTimes.length;
                _state.eta_s = Math.round(avg * (_state.stepsTotal - _state.stepsDone));
            }
            _state.activeAgent = '';
            _progress(m.progress_pct);
            _scheduleFlowRender();
            _renderAgents();
            _updateTokenKpi();
            _updateEtaKpi();
            return _timeline(m);
        }
        if (t === 'execution_started') {
            _hint(_L.executingChanges);
            return _timeline(m);
        }
        if (t === 'execution_done') {
            _hint(_L.executionDone);
            return _timeline(m);
        }
        if (t === 'round_started' || t === 'round_done' || t === 'synthesis_started' || t === 'synthesis_done') {
            // Update ETA from round_done
            if (t === 'round_done' && m.eta_s != null) _state.eta_s = m.eta_s;
            _updateEtaKpi();
            return _timeline(m);
        }
        if (t === 'run_done') {
            _state.status = 'completed';
            _state.stepsDone = m.steps_count || _state.stepsDone;
            _state.stepsTotal = m.steps_count || _state.stepsTotal;
            _state.totalInputTokens = m.total_input_tokens || _state.totalInputTokens;
            _state.totalOutputTokens = m.total_output_tokens || _state.totalOutputTokens;
            _state.eta_s = null;
            _progress(100);
            _badge('completed');
            _setRunning(false);
            _hint('✅ ' + _L.completed);
            _result(m.final_output || '', { status: 'completed' });
            _updateTokenKpi();
            _updateEtaKpi();
            // Play completion sound
            _playSound('complete');
            return _timeline(m);
        }
        if (t === 'error') {
            _state.status = 'failed';
            _badge('failed');
            _hint('❌ Ошибка: ' + (m.message || 'неизвестная ошибка'));
            _setRunning(false);
            _result(m.final_output || m.message || '', { status: 'failed' });
            _playSound('error');
            return _timeline(m);
        }
        _timeline(m);
    }

    function _timeline(e) {
        var wrap = _el('orch-timeline');
        if (!wrap) return;
        var d = document.createElement('div');
        d.className = 'orch-event orch-event-' + _safeClass(e.type || 'event');

        // Expandable detail for step_done with output preview
        var detailHtml = _esc(_detail(e));
        var expandHtml = '';
        if (e.type === 'step_done' && e.preview && e.preview.length > 60) {
            var fullPreview = _esc(e.preview);
            expandHtml = '<div class="orch-event-expandable" style="display:none"><pre class="orch-event-preview">' + fullPreview + '</pre></div>' +
                '<button class="orch-event-expand-btn">' + _L.expandDetail + '</button>';
        }

        d.innerHTML =
            '<div class="orch-event-title">' + _esc(_title(e)) + '</div>' +
            '<div class="orch-event-detail">' + detailHtml + '</div>' +
            _modelBadge(e) +
            _tokenBadge(e) +
            _mismatchWarning(e) +
            expandHtml +
            '<div class="orch-event-time">' + _time() + '</div>';

        // Wire expand button
        var expandBtn = d.querySelector('.orch-event-expand-btn');
        if (expandBtn) {
            expandBtn.addEventListener('click', function() {
                var panel = d.querySelector('.orch-event-expandable');
                if (panel) {
                    var visible = panel.style.display !== 'none';
                    panel.style.display = visible ? 'none' : 'block';
                    this.textContent = visible ? _L.expandDetail : _L.collapseDetail;
                }
            });
        }

        // Apply filter visibility
        if (_eventFilter !== 'all') {
            var show = true;
            if (_eventFilter === 'steps') show = e.type === 'step_started' || e.type === 'step_done';
            else if (_eventFilter === 'errors') show = e.type === 'error' || e.type === 'cancelled' || e.type === 'synthesis_skipped';
            else if (_eventFilter === 'rounds') show = e.type === 'round_started' || e.type === 'round_done' || e.type === 'synthesis_started' || e.type === 'synthesis_done';
            else if (_eventFilter === 'layers') show = e.type === 'layer_started' || e.type === 'layer_done' || e.type === 'step_done';
            if (!show) d.style.display = 'none';
        }

        wrap.appendChild(d);
        if (_autoScroll) wrap.scrollTop = wrap.scrollHeight;
    }

    function _title(e) {
        var t = e.type || '';
        if (t === 'socket') return e.message || _L.eventTitles.socket;
        if (t === 'info') return 'ℹ️ ' + (e.message || '');
        if (t === 'run_accepted') return _L.eventTitles.run_accepted;
        if (t === 'run_started') {
            var modeName = _L.modeNames[e.mode] || e.mode || '?';
            return '🚀 Запуск начат (' + modeName + (e.apply_changes ? ', выполнение' : ', только план') + ')';
        }
        if (t === 'layer_started') return '📦 Слой ' + (e.layer || '?') + '/' + (e.total_layers || '?') + ' начат (' + (e.agents_in_layer || 0) + ' агентов)';
        if (t === 'layer_done') return '📦 Слой ' + (e.layer || '?') + '/' + (e.total_layers || '?') + ' завершён';
        if (t === 'step_started') return '⚡ Агент запущен: ' + (e.agent_name || 'Агент') + (e.round ? ' (раунд ' + e.round + ')' : '');
        if (t === 'step_done') return '✅ Агент завершил: ' + (e.agent_name || 'Агент') + (e.round ? ' (раунд ' + e.round + ')' : '') + (e.elapsed_s ? ' [' + e.elapsed_s + 's]' : '');
        if (t === 'round_started') return '🔄 Раунд ' + (e.round || '?') + ' начат';
        if (t === 'round_done') {
            var roundInfo = '🔄 Раунд ' + (e.round || '?') + (e.complete ? ' — завершено' : ' — продолжение');
            if (e.round_elapsed_s) roundInfo += ' [' + e.round_elapsed_s + 's]';
            if (e.eta_s) roundInfo += ' ETA: ~' + _fmtTime(e.eta_s);
            return roundInfo;
        }
        if (t === 'synthesis_started') return '🔬 ' + _L.eventTitles.synthesis_started;
        if (t === 'synthesis_done') return '🔬 ' + _L.eventTitles.synthesis_done;
        if (t === 'synthesis_skipped') return '⚠ Синтез пропущен';
        if (t === 'execution_started') return '🛠 Исполнение начато: ' + (e.agent_name || 'Executor');
        if (t === 'execution_done') return '🛠 Исполнение завершено: ' + (e.agent_name || 'Executor');
        if (t === 'run_done') {
            var totalIn = e.total_input_tokens || 0;
            var totalOut = e.total_output_tokens || 0;
            var total = totalIn + totalOut;
            var suffix = '';
            if (total > 0) {
                if (totalIn <= 0 && totalOut > 0) suffix = ' (~' + _fmtTokens(totalOut) + ' out)';
                else suffix = ' (' + _fmtTokens(total) + ' tok)';
            }
            return '🏁 ' + _L.eventTitles.run_done + suffix;
        }
        if (t === 'error') return '❌ ' + _L.eventTitles.error;
        if (t === 'cancelled') return '⏹ ' + _L.eventTitles.cancelled;
        if (t === 'decompose') return '🧠 Декомпозиция';
        return t || 'событие';
    }

    function _detail(e) {
        if (e.type === 'step_started') {
            return (e.role || 'worker') + ' через ' + _backendLabel(e.backend);
        }
        if (e.type === 'step_done') {
            var info = (e.role || 'worker') + ' через ' + _backendLabel(e.backend);
            if (e.provider || e.model) {
                info += ' │ Модель: ' + (e.provider || '?') + '/' + (e.model || '?');
            }
            if (e.requested_model && e.model && e.requested_model !== e.model) {
                info += ' ⚠ (запрошено: ' + e.requested_model + ')';
            }
            if (e.tools && e.tools.length) {
                info += ' │ Инструменты: ' + _formatTools(e.tools, e.backend);
            }
            if (e.input_tokens || e.output_tokens) {
                info += ' │ Токены: ' + _tokenText(e.input_tokens || 0, e.output_tokens || 0, e.backend, { compact: false });
            }
            if (e.layer) {
                info += ' │ Слой: ' + e.layer;
            }
            return info;
        }
        if (e.type === 'run_started') {
            var dagInfo = e.dag && e.dag.total_layers ? ', ' + e.dag.total_layers + ' DAG-слоёв' : '';
            return e.agents + ' агентов, макс. раундов: ' + (e.max_rounds || '—') + dagInfo;
        }
        if (e.type === 'run_done') return 'Выполнено шагов: ' + (e.steps_count || 0);
        if (e.type === 'execution_done') return _short(e.preview || '', 160);
        if (e.type === 'synthesis_done') return _short(e.preview || '', 160);
        if (e.type === 'synthesis_skipped') return e.reason ? ('Причина: ' + e.reason) : '';
        if (e.type === 'layer_started') return (e.agents_in_layer || 0) + ' агентов выполняются параллельно';
        if (e.type === 'error' || e.type === 'cancelled') return e.message || '';
        if (e.type === 'decompose') return e.message || '';
        return '';
    }

    function _mismatchWarning(e) {
        if (e.type !== 'step_done') return '';
        if (!e.requested_model || !e.model || e.requested_model === e.model) return '';
        return '<div class="orch-event-mismatch">⚠ Модель не совпадает: запрошено <b>' + _esc(e.requested_model) + '</b>, использовано <b>' + _esc(e.model) + '</b></div>';
    }

    function _modelBadge(e) {
        if (e.type !== 'step_done' && e.type !== 'step_started') return '';
        var parts = [];
        if (e.provider) parts.push(e.provider);
        if (e.model) parts.push(e.model);
        if (!parts.length) return '';
        return '<div class="orch-event-model-badge">' + _esc(parts.join(' / ')) + '</div>';
    }

    function _tokenBadge(e) {
        if (e.type !== 'step_done') return '';
        if (!e.input_tokens && !e.output_tokens) return '';
        return '<div class="orch-event-token-badge">🔤 ' + _esc(_tokenText(e.input_tokens || 0, e.output_tokens || 0, e.backend, { compact: false })) + '</div>';
    }

    function _backendLabel(backend) {
        if (backend === 'provider_api') return 'API';
        if (backend === 'claude_code_cli') return 'Claude CLI';
        if (backend === 'codex_cli') return 'Codex CLI';
        if (backend === 'cursor_cli') return 'Cursor CLI';
        return backend || '?';
    }

    function _badge(status) {
        var el = _el('orch-run-status'); if (!el) return;
        el.className = 'orch-badge status-' + status;
        el.textContent = _L.statuses[status] || status;
    }
    function _socketBadge() {
        var el = _el('orch-socket-status'); if (!el) return;
        el.className = 'orch-badge socket-' + _socket;
        var labels = { connected: 'подключён', connecting: 'подключение...', disconnected: 'отключён', error: 'ошибка' };
        el.textContent = 'Сокет: ' + (labels[_socket] || _socket);
    }
    function _progress(pct) {
        var total = _state.stepsTotal || 0;
        var val = (typeof pct === 'number') ? Math.max(0, Math.min(100, pct)) : (total ? Math.round((_state.stepsDone / total) * 100) : 0);
        var fill = _el('orch-progress-fill'); if (fill) fill.style.width = val + '%';
        var label = _el('orch-progress-label'); if (label) label.textContent = val > 0 ? val + '%' : '';
        _setText('orch-kpi-progress', _state.stepsDone + '/' + (total || '?'));
        _setText('orch-kpi-run', _short(_state.runId, 8) || '-');
    }
    function _updateTokenKpi() {
        var totalIn = _state.totalInputTokens || 0;
        var totalOut = _state.totalOutputTokens || 0;
        var total = totalIn + totalOut;
        if (total <= 0) {
            _setText('orch-kpi-tokens', '0');
            return;
        }
        if (totalIn <= 0 && totalOut > 0) {
            _setText('orch-kpi-tokens', '~' + _fmtTokens(totalOut) + ' out');
            return;
        }
        _setText('orch-kpi-tokens', _fmtTokens(total));
    }
    function _updateEtaKpi() {
        if (_state.eta_s && _state.status === 'running') {
            _setText('orch-kpi-eta', '~' + _fmtTime(_state.eta_s));
        } else {
            _setText('orch-kpi-eta', _state.status === 'running' ? '...' : '—');
        }
    }

    function _kpis() { _progress(); _setText('orch-kpi-session', _short(_state.sessionId, 10) || '-'); _setText('orch-kpi-run', _short(_state.runId, 8) || '-'); _updateTokenKpi(); _updateEtaKpi(); }
    function _hint(text) { _setText('orch-live-hint', text || ''); }
    function _result(text, meta) {
        var r = _el('orch-result'); if (!r) return;
        var copyBtn = _el('orch-copy-btn');
        var exportBtn = _el('orch-export-btn');
        var autoFixBtn = _el('orch-autofix-btn');
        var statusBorder = _el('orch-result-status-border');
        var runStatus = meta && meta.status ? meta.status : _state.status;
        _state.lastReportText = String(text || '');
        _state.lastReportStatus = String(runStatus || '');
        if (text) {
            // Render markdown if marked.js is available, otherwise plain text
            if (window.marked) {
                try {
                    var html = marked.parse(text);
                    if (window.DOMPurify) html = DOMPurify.sanitize(html);
                    r.innerHTML = '<div class="orch-result-md">' + html + '</div>';
                } catch (e) {
                    r.innerHTML = '<pre>' + _esc(text) + '</pre>';
                }
            } else {
                r.innerHTML = '<pre>' + _esc(text) + '</pre>';
            }
            if (copyBtn) copyBtn.style.display = 'inline-block';
            if (exportBtn) exportBtn.style.display = 'inline-block';
            var outcome = _classifyOutcome(text, runStatus);
            if (autoFixBtn) {
                autoFixBtn.style.display = outcome === 'success' ? 'none' : 'inline-block';
            }
            // Update status border
            if (statusBorder) {
                statusBorder.className = 'orch-result-status-border';
                if (outcome === 'success') statusBorder.classList.add('status-success');
                else if (outcome === 'failed') statusBorder.classList.add('status-failed');
                else statusBorder.classList.add('status-warning');
            }
            _renderNextActions(text, runStatus);
        } else {
            r.innerHTML = '<div class="orch-result-empty">' + _L.noOutput + '</div>';
            if (copyBtn) copyBtn.style.display = 'none';
            if (exportBtn) exportBtn.style.display = 'none';
            if (autoFixBtn) autoFixBtn.style.display = 'none';
            if (statusBorder) statusBorder.className = 'orch-result-status-border';
            _renderNextActions('', runStatus);
        }
    }

    function _renderNextActions(reportText, runStatus) {
        var host = _el('orch-next-actions');
        if (!host) return;
        var commands = _buildNextCommands(reportText, runStatus);
        _state.nextCommands = commands;
        if (!commands.length) {
            host.style.display = 'none';
            host.innerHTML = '';
            return;
        }
        var html = '<div class="orch-next-title">' + _esc(_L.nextCommandsTitle) + '</div>' +
            '<div class="orch-next-hint">' + _esc(_L.nextCommandsHint) + '</div>' +
            '<div class="orch-next-list">';
        for (var i = 0; i < commands.length; i++) {
            html +=
                '<button class="orch-next-cmd-btn" data-index="' + i + '" title="' + _esc(commands[i]) + '">' +
                    '<span class="orch-next-cmd-idx">' + (i + 1) + '</span>' +
                    '<span class="orch-next-cmd-text">' + _esc(_short(commands[i], 180)) + '</span>' +
                '</button>';
        }
        html += '</div>';
        host.innerHTML = html;
        host.style.display = 'block';
    }

    function _applyNextCommand(idx) {
        var command = _state.nextCommands[idx];
        if (!command) return;
        if (window.NexusChat && typeof NexusChat.sendQuickAction === 'function') {
            NexusChat.sendQuickAction(command);
            if (typeof NexusChat.showChat === 'function') NexusChat.showChat();
            _hint(_L.commandSent);
            return;
        }
        _setVal('orch-goal', command);
        var goal = _el('orch-goal');
        if (goal && typeof goal.focus === 'function') goal.focus();
        _hint(_L.commandFilled);
    }

    function _runAutoFix() {
        if (_running) return;
        var report = String(_state.lastReportText || '').trim();
        if (!report) {
            var result = _el('orch-result');
            report = result ? String(result.textContent || '').trim() : '';
        }
        if (!report) {
            _hint(_L.autoFixMissing);
            return;
        }
        var autoGoal = _buildAutoFixGoal(report);
        if (!autoGoal) {
            _hint(_L.autoFixMissing);
            return;
        }
        _setVal('orch-goal', autoGoal);
        _saveDraft();
        _hint(_L.autoFixReady);
        _run();
    }

    function _buildAutoFixGoal(reportText) {
        var report = String(reportText || '').trim();
        if (!report) return '';
        var baseGoal = String(_val('orch-goal') || '').trim();
        var issues = _extractReportItems(report, 5, 'issue');
        if (!issues.length) {
            var normalized = _normalizeReportLine(report.split(/\r?\n/)[0] || '');
            if (normalized) issues.push(normalized);
        }
        var issueLines = issues.map(function(x) { return '- ' + x; }).join('\n');
        var clippedReport = report.length > 2400 ? report.slice(0, 2400) + '\n...[clipped]' : report;
        return (
            'Goal: fix issues from the previous orchestrator run and finish successfully.\n\n' +
            'Original goal:\n' + (baseGoal || '(not provided)') + '\n\n' +
            'Critical issues from the report:\n' + (issueLines || '- Analyze and resolve key issues from the report.') + '\n\n' +
            'Previous run report:\n' + clippedReport + '\n\n' +
            'Response requirements:\n' +
            '1) root cause for each issue\n' +
            '2) precise file changes (files/patch)\n' +
            '3) verification commands\n' +
            '4) residual risks'
        );
    }

    function _buildNextCommands(reportText, runStatus) {
        var text = String(reportText || '').trim();
        if (!text) return [];
        var outcome = _classifyOutcome(text, runStatus);
        var items = _extractReportItems(
            text,
            outcome === 'success' ? 4 : 6,
            outcome === 'success' ? 'success' : 'issue'
        );

        if (outcome === 'success') {
            var topSuccess = items[0] || 'итоговый результат';
            var secondSuccess = items[1] || 'проверки и валидация';
            return [
                'Сформируй post-release checklist на основе отчёта: "' + topSuccess + '". Укажи команды проверки.',
                'Подготовь commit message и changelog по пунктам: "' + secondSuccess + '".',
                'Предложи 3 следующих улучшения, опираясь на итоговый отчёт и риски поддержки.'
            ];
        }

        var issueA = items[0] || 'критическую ошибку из отчёта';
        var issueB = items[1] || 'вторую по приоритету проблему';
        var recovery = outcome === 'failed'
            ? 'Сделай безопасный план повторного запуска после фиксов: критерии готовности, порядок шагов, проверки.'
            : 'Преобразуй оставшиеся проблемы в план до полного успеха: приоритеты, владельцы, проверки.';

        return [
            'Исправь проблему: "' + issueA + '". Дай минимальный патч, список файлов и команды верификации.',
            'Разбери и устрани: "' + issueB + '". Покажи root-cause и как избежать повтора.',
            recovery
        ];
    }

    function _classifyOutcome(text, runStatus) {
        var status = String(runStatus || '').toLowerCase();
        if (status === 'failed' || status === 'cancelled') return 'failed';

        var lower = String(text || '').toLowerCase();
        var failMarkers = ['failed', 'failure', 'critical error', 'run failed', 'timeout', 'rollback', 'ошибк', 'критичес', 'таймаут', 'сбой', 'откат'];
        var warnMarkers = ['partially', 'частич', 'problem', 'issue', 'warning', 'risk', 'конфликт', 'проблем', 'риск', 'не удалось', 'synthesis_skipped'];
        var successMarkers = ['success', 'completed', 'успеш', 'завершен', 'all checks passed', 'done'];

        var failHits = _countMarkerHits(lower, failMarkers);
        var warnHits = _countMarkerHits(lower, warnMarkers);
        var successHits = _countMarkerHits(lower, successMarkers);

        // Backend said 'completed' — trust it unless text has overwhelming evidence of failure.
        // LLM synthesis often contains words like "partially", "problem", "critical" as part of
        // normal analysis output — these should NOT override a successful backend status.
        if (status === 'completed') {
            // Only override to failed if there are MANY fail markers AND they outweigh success markers
            if (failHits >= 4 && failHits > successHits * 2) return 'failed';
            if (failHits >= 2 && successHits === 0 && lower.indexOf('run failed') >= 0) return 'warning';
            if (successHits > 0 || failHits < 2) return 'success';
            return 'warning';
        }

        if (failHits >= 2 || lower.indexOf('critical') >= 0 || lower.indexOf('критичес') >= 0) return 'failed';
        if (warnHits > 0 || failHits > 0) return 'warning';
        if (successHits > 0) return 'success';
        return 'warning';
    }

    function _countMarkerHits(text, markers) {
        var hits = 0;
        for (var i = 0; i < markers.length; i++) {
            if (text.indexOf(markers[i]) >= 0) hits += 1;
        }
        return hits;
    }

    function _extractReportItems(text, limit, mode) {
        var lines = String(text || '').split(/\r?\n/);
        var out = [];
        var seen = {};
        var issueRe = /(error|failed|failure|timeout|conflict|problem|issue|rollback|critical|ошиб|сбой|таймаут|конфликт|проблем|откат|уязвим)/i;
        var successRe = /(success|completed|done|verified|рекомендац|действия|next steps|checklist|успеш|заверш|выполн)/i;
        for (var i = 0; i < lines.length; i++) {
            var cleaned = _normalizeReportLine(lines[i]);
            if (!cleaned || cleaned.length < 12) continue;
            if (mode === 'issue' && !issueRe.test(cleaned)) continue;
            if (mode === 'success' && !successRe.test(cleaned)) continue;
            var key = cleaned.toLowerCase();
            if (seen[key]) continue;
            seen[key] = true;
            out.push(cleaned);
            if (out.length >= limit) break;
        }
        return out;
    }

    function _normalizeReportLine(line) {
        var cleaned = String(line || '').trim();
        if (!cleaned) return '';
        cleaned = cleaned
            .replace(/^[-*•]\s+/, '')
            .replace(/^\d+[\.\)]\s+/, '')
            .replace(/^#{1,6}\s+/, '')
            .replace(/\*\*/g, '')
            .replace(/`/g, '')
            .replace(/\s+/g, ' ')
            .trim();
        if (!cleaned) return '';
        if (/^(implementation plan|execution report|actions taken|recommendations|next steps|observed failures|goal|final output|действия|рекомендации|причины отказа)$/i.test(cleaned)) {
            return '';
        }
        // Filter out LLM meta-narration and status-report headers
        if (/^(общий статус|статус интеграции|integration status|overall (status|result)|synthesis|синтез|we received|мы получили|synthesizing|частично успешн|partially successful)/i.test(cleaned)) {
            return '';
        }
        return cleaned;
    }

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
    function _expectSteps(mode, agents, rounds) { if (mode === 'agentic_loop') return Math.max(1, parseInt(rounds || 1, 10)) * 3; return Math.max(1, parseInt(agents || 0, 10)); }
    function _rounds() { var n = parseInt(_val('orch-rounds') || '3', 10); if (!Number.isFinite(n)) n = 3; return Math.max(1, Math.min(10, n)); }
    function _resetRun() {
        _state.runId = ''; _state.status = 'idle'; _state.mode = ''; _state.stepsDone = 0; _state.stepsTotal = 0; _state.startedAt = 0;
        _state.doneAgents = {}; _state.activeAgent = ''; _state.agentMeta = {}; _state.dag = null;
        _state.totalInputTokens = 0; _state.totalOutputTokens = 0; _state.eta_s = null; _state.stepTimes = [];
        var t = _el('orch-timeline'); if (t) t.innerHTML = '';
        _result('');
        _progress(0);
        _setText('orch-kpi-elapsed', '00:00');
        _setText('orch-kpi-tokens', '0');
        _setText('orch-kpi-eta', '—');
        _scheduleFlowRender();
    }
    function _clearView() { _resetRun(); _badge('idle'); _hint(_L.waitingForRun); }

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
                var latestOutput = data.run.final_output || data.run.error_message || '';
                if (latestOutput) _result(latestOutput, { status: data.run.status || _state.status });
                if (_state.status === 'running') { _setRunning(true); _hint(_L.restoredSession); } else { _setRunning(false); }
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

    // ── Sound notifications ──
    function _playSound(type) {
        try {
            if (window.NexusSounds && typeof window.NexusSounds.play === 'function') {
                window.NexusSounds.play(type === 'complete' ? 'success' : 'error');
            }
        } catch (e) {}
    }

    // ── Utility functions ──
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
    function _fmtTokens(n) {
        if (!n || n < 1) return '0';
        if (n >= 1000000) return (n / 1000000).toFixed(1) + 'M';
        if (n >= 1000) return (n / 1000).toFixed(1) + 'K';
        return String(n);
    }
    function _isCliBackend(backend) {
        return backend === 'codex_cli' || backend === 'claude_code_cli' || backend === 'cursor_cli';
    }
    function _toolLabel(raw, backend) {
        var name = String(raw || '').trim();
        if (!name) return '';
        if (backend === 'codex_cli') {
            if (name === 'codex_item_completed') return 'Шаг Codex';
            if (name === 'codex_event') return 'Событие Codex';
        }
        if (backend === 'claude_code_cli') {
            if (name === 'claude_event') return 'Событие Claude';
        }
        return name.replace(/_/g, ' ');
    }
    function _formatTools(tools, backend) {
        if (!Array.isArray(tools) || !tools.length) return '';
        var counts = {};
        var order = [];
        tools.forEach(function(item) {
            var label = _toolLabel(item, backend);
            if (!label) return;
            if (!counts[label]) {
                counts[label] = 0;
                order.push(label);
            }
            counts[label] += 1;
        });
        if (!order.length) return '';
        var parts = order.map(function(label) {
            var count = counts[label] || 0;
            return count > 1 ? (label + ' ×' + count) : label;
        });
        if (parts.length > 5) {
            var more = parts.length - 5;
            parts = parts.slice(0, 5);
            parts.push('+' + more + ' ещё');
        }
        return parts.join(', ');
    }
    function _tokenText(inputTokens, outputTokens, backend, options) {
        var inTok = inputTokens || 0;
        var outTok = outputTokens || 0;
        var compact = !!(options && options.compact);
        if (!_isCliBackend(backend)) {
            return _fmtTokens(inTok) + ' → ' + _fmtTokens(outTok);
        }
        if (compact) {
            if (outTok > 0) return 'in: н/д · out: ~' + _fmtTokens(outTok);
            return 'in: н/д';
        }
        if (outTok > 0) return 'вход: н/д, выход: ~' + _fmtTokens(outTok) + ' (оценка)';
        return 'вход: н/д';
    }
    function _fmtTime(sec) {
        if (!sec || sec < 1) return '—';
        if (sec < 60) return Math.round(sec) + 'с';
        var m = Math.floor(sec / 60);
        var s = Math.round(sec % 60);
        return m + 'м ' + s + 'с';
    }

    return { render: render, renderEmbedded: renderEmbedded, setSessionContext: setSessionContext, refreshSession: refreshSession };
})();
