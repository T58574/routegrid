window.NexusChat = (function() {
    var TOOL_ICONS = {
        "web_search": "search", "fetch_webpage": "globe", "execute_python": "code",
        "execute_shell": "terminal", "take_screenshot": "camera", "get_weather": "cloud-sun",
        "get_exchange_rate": "currency", "get_news": "newspaper", "open_application": "rocket",
        "close_application": "x-circle", "get_system_info": "cpu", "list_running_apps": "list",
        "git_command": "git-branch", "create_file": "file-plus", "create_folder": "folder-plus",
        "delete_file": "trash", "delete_folder": "trash", "rename": "edit",
        "copy_file": "copy", "list_directory": "folder", "read_file": "file-text",
        "list_windows": "monitor", "focus_window": "monitor", "minimize_window": "minimize",
        "maximize_window": "maximize", "close_window": "x-circle", "move_window": "move",
        "set_volume": "volume", "get_volume": "volume", "set_mute": "volume-x",
        "create_note": "edit-3", "list_notes": "list", "toggle_note": "check-square",
        "delete_note": "trash", "create_reminder": "bell", "list_reminders": "bell",
        "delete_reminder": "trash", "auto_continue": "brain",
        "manage_feed": "rss", "check_feed_now": "rss",
    };

    var TOOL_LABELS = {
        "web_search": "Поиск в интернете", "fetch_webpage": "Чтение страницы",
        "execute_python": "Выполнение кода", "execute_shell": "Выполнение команды",
        "take_screenshot": "Скриншот", "get_weather": "Погода",
        "get_exchange_rate": "Курс валют", "get_news": "Новости",
        "open_application": "Запуск приложения", "close_application": "Закрытие приложения",
        "get_system_info": "Системная информация", "list_running_apps": "Список процессов",
        "git_command": "Git", "create_file": "Создание файла",
        "create_folder": "Создание папки", "delete_file": "Удаление файла",
        "delete_folder": "Удаление папки", "rename": "Переименование",
        "copy_file": "Копирование файла", "list_directory": "Список файлов",
        "read_file": "Чтение файла",
        "list_windows": "Список окон", "focus_window": "Фокус окна",
        "minimize_window": "Сворачивание окна", "maximize_window": "Разворачивание окна",
        "close_window": "Закрытие окна", "move_window": "Перемещение окна",
        "set_volume": "Громкость", "get_volume": "Громкость", "set_mute": "Без звука",
        "create_note": "Создание заметки", "list_notes": "Список заметок",
        "toggle_note": "Отметка заметки", "delete_note": "Удаление заметки",
        "create_reminder": "Создание напоминания", "list_reminders": "Список напоминаний",
        "delete_reminder": "Удаление напоминания", "auto_continue": "Думаю...",
        "manage_feed": "Управление фидами", "check_feed_now": "Проверка фида",
    };

    var SVG_PATHS = {
        search: '<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>',
        globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
        code: '<polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/>',
        terminal: '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
        camera: '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
        'cloud-sun': '<path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"/>',
        currency: '<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
        newspaper: '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/>',
        rocket: '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="M12 15l-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/>',
        'x-circle': '<circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/>',
        cpu: '<rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/>',
        list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
        'git-branch': '<line x1="6" y1="3" x2="6" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
        'file-plus': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/>',
        'folder-plus': '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/><line x1="12" y1="11" x2="12" y2="17"/><line x1="9" y1="14" x2="15" y2="14"/>',
        trash: '<polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
        edit: '<path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/>',
        copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
        folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
        'file-text': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/>',
        monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><line x1="8" y1="21" x2="16" y2="21"/><line x1="12" y1="17" x2="12" y2="21"/>',
        minimize: '<polyline points="4 14 10 14 10 20"/><line x1="3" y1="21" x2="10" y2="14"/>',
        maximize: '<polyline points="15 3 21 3 21 9"/><line x1="21" y1="3" x2="14" y2="10"/>',
        move: '<polyline points="5 9 2 12 5 15"/><polyline points="9 5 12 2 15 5"/><polyline points="15 19 12 22 9 19"/><polyline points="19 9 22 12 19 15"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="12" y1="2" x2="12" y2="22"/>',
        volume: '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>',
        'volume-x': '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/>',
        'edit-3': '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/>',
        'check-square': '<polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>',
        bell: '<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>',
        brain: '<path d="M12 2a7 7 0 0 1 7 7c0 3-2 5-4 6.5V18H9v-2.5C7 14 5 12 5 9a7 7 0 0 1 7-7z"/><line x1="9" y1="22" x2="15" y2="22"/>',
        rss: '<path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/>',
        gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09"/>',
    };

    function _svgIcon(name, size) {
        size = size || 16;
        var paths = SVG_PATHS[name] || SVG_PATHS['gear'];
        return '<svg width="' + size + '" height="' + size + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + paths + '</svg>';
    }

    // ── Text processing helpers ─────────────────────────────────

    function _processThinkingBlocks(text) {
        // Complete <think>/<thinking> blocks → collapsed details
        text = text.replace(/<think(?:ing)?>([\s\S]*?)<\/think(?:ing)?>/g, function(m, content) {
            return '<details class="thinking-block"><summary>\ud83d\udcad Thinking</summary>\n\n' + content.trim() + '\n\n</details>';
        });
        // Incomplete block still streaming → open details
        text = text.replace(/<think(?:ing)?>([\s\S]*)$/, function(m, content) {
            return '<details class="thinking-block" open><summary>\ud83d\udcad Thinking...</summary>\n\n' + content.trim() + '\n\n</details>';
        });
        return text;
    }

    function _enhanceCodeBlocks(el) {
        if (typeof hljs === 'undefined') return;
        el.querySelectorAll('pre code').forEach(function(code) {
            if (code.dataset.highlighted) return;
            try { hljs.highlightElement(code); } catch(e) {}
            code.dataset.highlighted = 'true';
        });
        el.querySelectorAll('pre').forEach(function(pre) {
            if (pre.parentElement && pre.parentElement.classList.contains('code-block-wrapper')) return;
            var wrapper = document.createElement('div');
            wrapper.className = 'code-block-wrapper';
            pre.parentNode.insertBefore(wrapper, pre);
            wrapper.appendChild(pre);
            var btn = document.createElement('button');
            btn.className = 'code-copy-btn';
            btn.textContent = 'Copy';
            btn.addEventListener('click', function() {
                navigator.clipboard.writeText(pre.textContent).then(function() {
                    btn.textContent = 'Copied!';
                    btn.classList.add('copied');
                    setTimeout(function() { btn.textContent = 'Copy'; btn.classList.remove('copied'); }, 2000);
                });
            });
            wrapper.appendChild(btn);
        });
    }

    var _currentSessionId = null;
    var _sessionsListEl = null;
    var _messagesEl = null;
    var _inputEl = null;
    var _sendBtn = null;
    var _micBtn = null;
    var _imgBtn = null;
    var _imgInput = null;
    var _imgPreviewEl = null;
    var _pendingImage = null;
    var _isStreaming = false;
    var _isRecording = false;
    var _mediaRecorder = null;
    var _audioChunks = [];
    var _currentBotText = '';
    var _lastUserMessage = '';
    var _actionsEl = null;
    var _currentAudio = null;
    var _currentTtsBtn = null;
    var _audioContext = null;
    var _analyser = null;
    var _waveformEl = null;
    var _waveformBars = [];
    var _animFrameId = null;
    var _micStarting = false;

    // Working project state
    var _workingProjectEl = null;
    var _currentWorkingProject = null;

    // Agent response state
    var _agentResponseEl = null;
    var _activeToolCards = [];
    var _toolCounts = {};       // {Read: 3, Bash: 5, ...}
    var _toolSummaryEl = null;  // Compact summary when >TOOL_COLLAPSE_THRESHOLD
    var TOOL_COLLAPSE_THRESHOLD = 6;
    var _planEl = null;
    var _parallelPlanEl = null;
    var _chunkRafId = null;
    var _lastChunkRender = 0;
    var _streamingStarted = false;

    // Logs panel state
    var _logsViewEl = null;
    var _logsBtn = null;
    var _logsActive = false;

    function render(container) {
        var chatPage = document.createElement('div');
        chatPage.className = 'chat-page';

        var sessionsPanel = document.createElement('div');
        sessionsPanel.className = 'sessions-panel';

        var sessionsHeader = document.createElement('div');
        sessionsHeader.className = 'sessions-header';

        var sessionsTitle = document.createElement('span');
        sessionsTitle.textContent = 'Чаты';

        var newChatBtn = document.createElement('button');
        newChatBtn.className = 'new-chat-btn';
        newChatBtn.title = 'Новый чат';
        newChatBtn.textContent = '+';
        newChatBtn.addEventListener('click', _startNewSession);

        sessionsHeader.appendChild(sessionsTitle);
        sessionsHeader.appendChild(newChatBtn);

        _sessionsListEl = document.createElement('div');
        _sessionsListEl.className = 'sessions-list';
        _sessionsListEl.id = 'sessions-list';

        sessionsPanel.appendChild(sessionsHeader);
        sessionsPanel.appendChild(_sessionsListEl);

        var chatWrapper = document.createElement('div');
        chatWrapper.className = 'chat-wrapper';

        var chatContainer = document.createElement('div');
        chatContainer.className = 'chat-container';

        _messagesEl = document.createElement('div');
        _messagesEl.className = 'messages';
        _messagesEl.id = 'messages';

        var inputArea = document.createElement('div');
        inputArea.className = 'input-area';

        _micBtn = document.createElement('button');
        _micBtn.id = 'mic-btn';
        _micBtn.className = 'mic-btn';
        _micBtn.title = 'Голосовой ввод';
        _micBtn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>';

        _waveformEl = document.createElement('div');
        _waveformEl.className = 'voice-waveform hidden';
        for (var i = 0; i < 6; i++) {
            var bar = document.createElement('span');
            bar.className = 'waveform-bar';
            _waveformEl.appendChild(bar);
            _waveformBars.push(bar);
        }

        _imgBtn = document.createElement('button');
        _imgBtn.className = 'mic-btn img-btn';
        _imgBtn.title = 'Прикрепить изображение';
        _imgBtn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>';

        _imgInput = document.createElement('input');
        _imgInput.type = 'file';
        _imgInput.accept = 'image/*';
        _imgInput.style.display = 'none';

        _imgPreviewEl = document.createElement('div');
        _imgPreviewEl.className = 'img-preview hidden';

        _inputEl = document.createElement('textarea');
        _inputEl.id = 'chat-input';
        _inputEl.placeholder = 'Напиши сообщение...';
        _inputEl.rows = 1;

        _sendBtn = document.createElement('button');
        _sendBtn.id = 'send-btn';
        _sendBtn.textContent = '➤';

        inputArea.appendChild(_micBtn);
        inputArea.appendChild(_waveformEl);
        inputArea.appendChild(_imgBtn);
        inputArea.appendChild(_imgInput);
        inputArea.appendChild(_inputEl);
        inputArea.appendChild(_sendBtn);

        _actionsEl = document.createElement('div');
        _actionsEl.className = 'action-buttons';
        _actionsEl.style.display = 'none';

        _workingProjectEl = document.createElement('div');
        _workingProjectEl.className = 'working-project';
        _workingProjectEl.id = 'working-project';
        _workingProjectEl.addEventListener('click', _showWorkspaceSelector);

        // ── Chat container header with logs toggle ─────────────────
        var chatContainerHeader = document.createElement('div');
        chatContainerHeader.className = 'chat-container-header';

        _logsBtn = document.createElement('button');
        _logsBtn.className = 'chat-logs-toggle-btn';
        _logsBtn.title = 'Логи системы';
        _logsBtn.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg> Логи';
        _logsBtn.addEventListener('click', function() {
            if (_logsActive) { showChat(); } else { showLogs(); }
        });
        chatContainerHeader.appendChild(_logsBtn);

        var debugBtn = document.createElement('button');
        debugBtn.className = 'chat-logs-toggle-btn chat-debug-btn';
        debugBtn.title = 'Open diagnostics page';
        debugBtn.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M9 12l2 2 4-4"/></svg> Диагностика';
        debugBtn.addEventListener('click', function() {
            NexusApp.navigate('logs');
        });
        chatContainerHeader.appendChild(debugBtn);
        chatContainer.appendChild(chatContainerHeader);

        // ── Logs panel (initially hidden) ──────────────────────────
        _logsViewEl = document.createElement('div');
        _logsViewEl.className = 'chat-logs-panel';
        _logsViewEl.style.display = 'none';
        chatContainer.appendChild(_logsViewEl);

        chatContainer.appendChild(_messagesEl);
        chatContainer.appendChild(_actionsEl);
        chatContainer.appendChild(_imgPreviewEl);
        chatContainer.appendChild(_workingProjectEl);
        chatContainer.appendChild(inputArea);

        _logsActive = false;

        chatWrapper.appendChild(sessionsPanel);
        chatWrapper.appendChild(chatContainer);
        chatPage.appendChild(chatWrapper);

        // Activity log panel (right side of chat)
        if (window.NexusActivityLog) NexusActivityLog.render(chatPage);

        container.appendChild(chatPage);

        _sendBtn.addEventListener('click', sendMessage);
        _micBtn.addEventListener('click', _toggleRecording);
        _imgBtn.addEventListener('click', function() { _imgInput.click(); });
        _imgInput.addEventListener('change', _onImageSelected);
        _inputEl.addEventListener('keydown', function(e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
            }
        });
        _inputEl.addEventListener('input', _autoResize);

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && _isStreaming) {
                e.preventDefault();
                NexusAPI.cancelMessage();
                _isStreaming = false;
                _currentBotText = '';
                _agentResponseEl = null;
                _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;
                _removeTyping();
                _updateSendButton();
                _showActions();
            }
        });

        _loadSessions();
        _loadWorkspace();
        _inputEl.focus();
    }

    function _autoResize() {
        _inputEl.style.height = 'auto';
        _inputEl.style.height = Math.min(_inputEl.scrollHeight, 120) + 'px';
    }

    // ── Session management ─────────────────────────────────────────

    async function _loadSessions() {
        try {
            var data = await NexusAPI.get('/api/sessions');
            _renderSessionsList(data.sessions);
        } catch(e) {
            console.error('Failed to load sessions:', e);
        }
    }

    function _renderSessionsList(sessions) {
        if (!_sessionsListEl) return;
        _sessionsListEl.innerHTML = '';
        sessions.forEach(function(s) {
            var item = document.createElement('div');
            item.className = 'session-item' + (s.id === _currentSessionId ? ' active' : '');
            item.dataset.id = s.id;

            var nameEl = document.createElement('span');
            nameEl.className = 'session-item-name';
            nameEl.textContent = s.name || 'Новый чат';

            var delBtn = document.createElement('button');
            delBtn.className = 'session-delete-btn';
            delBtn.title = 'Удалить';
            delBtn.textContent = '×';
            delBtn.addEventListener('click', function(e) {
                e.stopPropagation();
                _deleteSession(s.id);
            });

            item.appendChild(nameEl);
            item.appendChild(delBtn);
            item.addEventListener('click', function() { _switchSession(s.id); });
            _sessionsListEl.appendChild(item);
        });
    }

    async function _switchSession(sessionId) {
        if (sessionId === _currentSessionId) return;
        _currentSessionId = sessionId;
        _messagesEl.innerHTML = '';
        try {
            var data = await NexusAPI.get('/api/sessions/' + sessionId + '/messages');
            for (var i = 0; i < data.messages.length; i++) {
                var msg = data.messages[i];
                if (msg.role === 'user') {
                    _addUserBubble(msg.content);
                } else if (msg.role === 'assistant') {
                    var bubble = _addBotBubble();
                    try {
                        var processed = _processThinkingBlocks(msg.content);
                        bubble.innerHTML = DOMPurify.sanitize(marked.parse(processed, { breaks: true, gfm: true }));
                        _enhanceCodeBlocks(bubble);
                    } catch(e) {
                        bubble.textContent = msg.content;
                    }
                }
            }
        } catch(e) {
            console.error('Failed to load session messages:', e);
        }
        _highlightActiveSession();
        _scrollToBottom();
    }

    function _startNewSession() {
        _currentSessionId = null;
        if (_messagesEl) _messagesEl.innerHTML = '';
        _hideActions();
        _highlightActiveSession();
    }

    async function _deleteSession(sessionId) {
        try {
            await NexusAPI.httpDelete('/api/sessions/' + sessionId);
        } catch(e) {
            console.error('Failed to delete session:', e);
        }
        if (_currentSessionId === sessionId) _startNewSession();
        _loadSessions();
    }

    function _highlightActiveSession() {
        if (!_sessionsListEl) return;
        _sessionsListEl.querySelectorAll('.session-item').forEach(function(el) {
            el.classList.toggle('active', el.dataset.id === _currentSessionId);
        });
    }

    // ── Message sending ───────────────────────────────────────────

    function sendMessage() {
        if (_isStreaming) return;
        var text = _inputEl.value.trim();

        if (_pendingImage) {
            if (!text && !_pendingImage) return;
            _sendImageMessage(text);
            return;
        }

        if (!text) return;
        _lastUserMessage = text;
        _inputEl.value = '';
        _inputEl.style.height = 'auto';
        _hideActions();

        _addUserBubble(text);
        _showTyping();
        _isStreaming = true;
        _currentBotText = '';
        _agentResponseEl = null;
        _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;
        _planEl = null;
        _parallelPlanEl = null;
        _updateSendButton();

        NexusAPI.sendMessage(text, _currentSessionId);
    }

    function _sendImageMessage(caption) {
        var file = _pendingImage;
        var displayCaption = caption || 'Изображение';
        _lastUserMessage = displayCaption;
        _inputEl.value = '';
        _inputEl.style.height = 'auto';
        _clearImagePreview();
        _hideActions();

        _addUserImageBubble(file, caption);
        _showTyping();
        _isStreaming = true;
        _currentBotText = '';
        _agentResponseEl = null;
        _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;
        _updateSendButton();

        var formData = new FormData();
        formData.append('file', file);
        if (caption) formData.append('caption', caption);

        NexusAPI.postForm('/api/chat/image', formData)
            .then(function(data) {
                _removeTyping();
                _isStreaming = false;
                _agentResponseEl = null;
                if (data.response) {
                    var bubble = _addBotBubble();
                    try {
                        var processed = _processThinkingBlocks(data.response);
                        bubble.innerHTML = DOMPurify.sanitize(marked.parse(processed, { breaks: true, gfm: true }));
                        _enhanceCodeBlocks(bubble);
                    } catch(e) {
                        bubble.textContent = data.response;
                    }
                    _addTtsButton(bubble, data.response);
                }
                _updateSendButton();
                _showActions();
                _scrollToBottom();
            })
            .catch(function(err) {
                console.error('Image upload error:', err);
                onError('Ошибка загрузки изображения');
            });
    }

    // ── DOM helpers ───────────────────────────────────────────────

    function _addUserBubble(text) {
        var msg = document.createElement('div');
        msg.className = 'message user';
        msg.textContent = text;
        _messagesEl.appendChild(msg);
        _scrollToBottom();
    }

    function _addUserImageBubble(file, caption) {
        var msg = document.createElement('div');
        msg.className = 'message user';
        var img = document.createElement('img');
        img.src = URL.createObjectURL(file);
        img.className = 'chat-image';
        msg.appendChild(img);
        if (caption) {
            var cap = document.createElement('div');
            cap.style.marginTop = '6px';
            cap.textContent = caption;
            msg.appendChild(cap);
        }
        _messagesEl.appendChild(msg);
        _scrollToBottom();
    }

    function _addBotBubble() {
        _removeTyping();
        var msg = document.createElement('div');
        msg.className = 'message bot';
        _messagesEl.appendChild(msg);
        _scrollToBottom();
        return msg;
    }

    function _getOrCreateAgentResponse() {
        if (_agentResponseEl) return _agentResponseEl;
        _removeTyping();
        _streamingStarted = false;

        var el = document.createElement('div');
        el.className = 'agent-response';

        var planContainer = document.createElement('div');
        planContainer.className = 'agent-plan-container';

        var toolsContainer = document.createElement('div');
        toolsContainer.className = 'agent-tools-container';

        var textEl = document.createElement('div');
        textEl.className = 'agent-text';

        var footerEl = document.createElement('div');
        footerEl.className = 'agent-footer';

        el.appendChild(planContainer);
        el.appendChild(toolsContainer);
        el.appendChild(textEl);
        el.appendChild(footerEl);

        _messagesEl.appendChild(el);
        _agentResponseEl = el;
        _scrollToBottom();
        return el;
    }

    function _showTyping() {
        _removeTyping();
        var el = document.createElement('div');
        el.className = 'message bot typing-msg';
        el.innerHTML = '<span class="typing-cursor"></span>';
        _messagesEl.appendChild(el);
        _scrollToBottom();
    }

    function _removeTyping() {
        var el = _messagesEl ? _messagesEl.querySelector('.typing-msg') : null;
        if (el) el.remove();
    }

    // ── Tool cards ────────────────────────────────────────────────

    function _addToolCard(toolName) {
        var resp = _getOrCreateAgentResponse();
        var container = resp.querySelector('.agent-tools-container');

        var card = document.createElement('div');
        card.className = 'tool-card tool-card-active';
        card.dataset.tool = toolName;

        var iconKey = TOOL_ICONS[toolName] || 'gear';
        var iconEl = document.createElement('span');
        iconEl.className = 'tool-card-icon';
        iconEl.innerHTML = _svgIcon(iconKey, 14);

        var nameEl = document.createElement('span');
        nameEl.className = 'tool-card-name';
        nameEl.textContent = TOOL_LABELS[toolName] || toolName;

        var spinnerEl = document.createElement('span');
        spinnerEl.className = 'tool-card-spinner';

        card.appendChild(iconEl);
        card.appendChild(nameEl);
        card.appendChild(spinnerEl);
        container.appendChild(card);

        _activeToolCards.push(card);
        _scrollToBottom();
    }

    // Claude tool summary (compact counter instead of individual pills)
    function _addClaudeTool(toolName) {
        _toolCounts[toolName] = (_toolCounts[toolName] || 0) + 1;

        var resp = _getOrCreateAgentResponse();
        var container = resp.querySelector('.agent-tools-container');

        if (!_toolSummaryEl) {
            _toolSummaryEl = document.createElement('div');
            _toolSummaryEl.className = 'tool-summary tool-summary-active';
            container.appendChild(_toolSummaryEl);
        }

        // Update summary content
        var total = 0;
        var parts = [];
        var keys = Object.keys(_toolCounts);
        for (var i = 0; i < keys.length; i++) {
            var k = keys[i];
            var c = _toolCounts[k];
            total += c;
            parts.push(k + '&nbsp;<span class="tool-summary-count">\u00d7' + c + '</span>');
        }
        _toolSummaryEl.innerHTML =
            '<span class="tool-summary-spinner"></span>' +
            '<span class="tool-summary-label">Claude работает</span>' +
            '<span class="tool-summary-total">' + total + '</span>' +
            '<div class="tool-summary-detail">' + parts.join('<span class="tool-summary-sep">\u00b7</span>') + '</div>';
        _scrollToBottom();
    }

    function _markAllToolsDone() {
        for (var i = 0; i < _activeToolCards.length; i++) {
            var card = _activeToolCards[i];
            card.classList.remove('tool-card-active');
            card.classList.add('tool-card-done');
            var spinner = card.querySelector('.tool-card-spinner');
            if (spinner) {
                spinner.innerHTML = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
                spinner.className = 'tool-card-check';
            }
        }
        _activeToolCards = [];

        // Finalize Claude tool summary
        if (_toolSummaryEl) {
            _toolSummaryEl.classList.remove('tool-summary-active');
            _toolSummaryEl.classList.add('tool-summary-done');
            var total = 0;
            var parts = [];
            var keys = Object.keys(_toolCounts);
            for (var j = 0; j < keys.length; j++) {
                var k = keys[j];
                total += _toolCounts[k];
                parts.push(k + '&nbsp;<span class="tool-summary-count">\u00d7' + _toolCounts[k] + '</span>');
            }
            _toolSummaryEl.innerHTML =
                '<span class="tool-summary-check"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3"><polyline points="20 6 9 17 4 12"/></svg></span>' +
                '<span class="tool-summary-label">Выполнено</span>' +
                '<span class="tool-summary-total">' + total + '</span>' +
                '<div class="tool-summary-detail">' + parts.join('<span class="tool-summary-sep">\u00b7</span>') + '</div>';
        }
        _toolCounts = {};
        _toolSummaryEl = null;
    }

    // ── Plan rendering ────────────────────────────────────────────

    function _escapeHTML(str) {
        var el = document.createElement('span');
        el.textContent = str;
        return el.innerHTML;
    }

    function _planStepIconSvg(status) {
        if (status === 'completed') return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><polyline points="20 6 9 17 4 12"/></svg>';
        if (status === 'in_progress') return '<div class="plan-spinner"></div>';
        if (status === 'failed') return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
        return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="8"/></svg>';
    }

    function _renderPlanHTML(plan) {
        var validStatuses = ['pending', 'in_progress', 'completed', 'failed'];
        var html = '<div class="plan-header">План</div>';
        html += '<div class="plan-steps">';
        for (var i = 0; i < plan.steps.length; i++) {
            var s = plan.steps[i];
            var status = validStatuses.indexOf(s.status) !== -1 ? s.status : 'pending';
            var cls = 'plan-step plan-step-' + status;
            html += '<div class="' + cls + '">';
            html += '<span class="plan-step-icon">' + _planStepIconSvg(status) + '</span>';
            html += '<span class="plan-step-text">' + _escapeHTML(s.description) + '</span>';
            html += '</div>';
        }
        html += '</div>';
        return html;
    }

    function onPlan(dataStr) {
        _removeTyping();
        try { var plan = JSON.parse(dataStr); } catch(e) { return; }
        var resp = _getOrCreateAgentResponse();
        var container = resp.querySelector('.agent-plan-container');
        _planEl = document.createElement('div');
        _planEl.className = 'plan-panel';
        _planEl.innerHTML = _renderPlanHTML(plan);
        container.appendChild(_planEl);
        _scrollToBottom();
    }

    function onPlanStep(dataStr) {
        if (!_planEl) return;
        try { var plan = JSON.parse(dataStr); } catch(e) { return; }
        _planEl.innerHTML = _renderPlanHTML(plan);
        _scrollToBottom();
    }

    function onPlanComplete(dataStr) {
        if (!_planEl) return;
        try { var plan = JSON.parse(dataStr); } catch(e) { return; }
        _planEl.innerHTML = _renderPlanHTML(plan);
        _planEl.classList.add('plan-complete');
        _planEl = null;
        _scrollToBottom();
    }

    // ── Parallel plan ─────────────────────────────────────────────

    function _renderParallelPlanHTML(plan) {
        var validStatuses = ['pending', 'in_progress', 'completed', 'failed'];
        var html = '<div class="plan-header">Параллельное выполнение</div>';
        html += '<div class="parallel-lanes">';
        for (var gi = 0; gi < plan.groups.length; gi++) {
            var group = plan.groups[gi];
            if (plan.groups.length > 1) {
                html += '<div class="parallel-group-label">Группа ' + group.id + '</div>';
            }
            for (var si = 0; si < group.steps.length; si++) {
                var step = group.steps[si];
                var status = validStatuses.indexOf(step.status) !== -1 ? step.status : 'pending';
                var cls = 'parallel-lane parallel-lane-' + status;
                html += '<div class="' + cls + '" data-step-id="' + step.id + '">';
                html += '<span class="plan-step-icon">' + _planStepIconSvg(status) + '</span>';
                html += '<span class="plan-step-text">' + _escapeHTML(step.description) + '</span>';
                html += '<span class="parallel-lane-tool"></span>';
                html += '</div>';
            }
        }
        html += '</div>';
        return html;
    }

    function onParallelPlan(dataStr) {
        _removeTyping();
        try { var plan = JSON.parse(dataStr); } catch(e) { return; }
        var resp = _getOrCreateAgentResponse();
        var container = resp.querySelector('.agent-plan-container');
        _parallelPlanEl = document.createElement('div');
        _parallelPlanEl.className = 'plan-panel';
        _parallelPlanEl.innerHTML = _renderParallelPlanHTML(plan);
        container.appendChild(_parallelPlanEl);
        _scrollToBottom();
    }

    function onSubagentEvent(dataStr) {
        if (!_parallelPlanEl) return;
        try { var event = JSON.parse(dataStr); } catch(e) { return; }
        var stepId = event.step_id;
        if (!stepId) return;
        var lane = _parallelPlanEl.querySelector('[data-step-id="' + stepId + '"]');
        if (!lane) return;
        var iconEl = lane.querySelector('.plan-step-icon');

        if (event.type === 'subagent_start') {
            lane.className = 'parallel-lane parallel-lane-running';
            if (iconEl) iconEl.innerHTML = _planStepIconSvg('in_progress');
        } else if (event.type === 'subagent_tool') {
            var toolEl = lane.querySelector('.parallel-lane-tool');
            if (toolEl && event.tool) toolEl.textContent = TOOL_LABELS[event.tool] || event.tool;
        } else if (event.type === 'subagent_complete') {
            lane.className = 'parallel-lane parallel-lane-completed';
            if (iconEl) iconEl.innerHTML = _planStepIconSvg('completed');
            var toolEl2 = lane.querySelector('.parallel-lane-tool');
            if (toolEl2) toolEl2.textContent = '';
        } else if (event.type === 'subagent_error') {
            lane.className = 'parallel-lane parallel-lane-failed';
            if (iconEl) iconEl.innerHTML = _planStepIconSvg('failed');
            var toolEl3 = lane.querySelector('.parallel-lane-tool');
            if (toolEl3) toolEl3.textContent = event.error || 'ошибка';
        }
        _scrollToBottom();
    }

    function onParallelPlanComplete(dataStr) {
        if (!_parallelPlanEl) return;
        _parallelPlanEl.classList.add('plan-complete');
        _parallelPlanEl = null;
        _scrollToBottom();
    }

    // ── Streaming chunk rendering (throttled 50ms) ────────────────

    function _renderMarkdown() {
        var resp = _agentResponseEl;
        if (!resp) return;
        var textEl = resp.querySelector('.agent-text');
        if (!textEl) return;
        try {
            var processed = _processThinkingBlocks(_currentBotText);
            textEl.innerHTML = DOMPurify.sanitize(marked.parse(processed, { breaks: true, gfm: true }));
        } catch(e) {
            textEl.textContent = _currentBotText;
        }
        _scrollToBottom();
    }

    function onChunk(text) {
        var resp = _getOrCreateAgentResponse();
        if (!_streamingStarted) {
            _streamingStarted = true;
            resp.classList.add('streaming');
        }
        _currentBotText += text;

        var now = performance.now();
        if (now - _lastChunkRender >= 50) {
            _renderMarkdown();
            _lastChunkRender = now;
        } else if (!_chunkRafId) {
            _chunkRafId = requestAnimationFrame(function() {
                _renderMarkdown();
                _lastChunkRender = performance.now();
                _chunkRafId = null;
            });
        }
    }

    // ── WebSocket event handlers ──────────────────────────────────

    function onTool(toolName) {
        _removeTyping();
        _addToolCard(toolName);
    }

    function onClaudeTool(toolName) {
        _removeTyping();
        _addClaudeTool(toolName);
    }

    function onToolDone() {
        _markAllToolsDone();
    }

    function _escapeHtml(str) {
        var div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    function _loadWorkspace() {
        NexusAPI.get('/api/workspace').then(function(data) {
            if (data && data.path) {
                _currentWorkingProject = data;
            } else {
                _currentWorkingProject = null;
            }
            _renderWorkspaceIndicator();
        }).catch(function() {
            _renderWorkspaceIndicator();
        });
    }

    function _renderWorkspaceIndicator() {
        if (!_workingProjectEl) return;
        var folderSvg = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>';
        var changeSvg = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M17 3a2.85 2.85 0 0 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>';

        if (_currentWorkingProject) {
            var docsLabel = _currentWorkingProject.has_docs ? '<span class="wp-docs-badge">CLAUDE.md</span>' : '';
            _workingProjectEl.innerHTML =
                '<span class="wp-icon">' + folderSvg + '</span>' +
                '<span class="wp-name">' + _escapeHtml(_currentWorkingProject.name) + '</span>' +
                docsLabel +
                '<span class="wp-path">' + _escapeHtml(_currentWorkingProject.path) + '</span>' +
                '<span class="wp-change">' + changeSvg + '</span>';
            _workingProjectEl.title = 'Рабочая зона: ' + _currentWorkingProject.path + ' (нажми чтобы сменить)';
        } else {
            _workingProjectEl.innerHTML =
                '<span class="wp-icon" style="opacity:0.4">' + folderSvg + '</span>' +
                '<span class="wp-empty">Рабочая зона не выбрана</span>' +
                '<span class="wp-change">' + changeSvg + '</span>';
            _workingProjectEl.title = 'Выбрать рабочую зону';
        }
    }

    function _showWorkspaceSelector() {
        // Remove existing modal
        var existing = document.getElementById('workspace-modal');
        if (existing) existing.remove();

        var overlay = document.createElement('div');
        overlay.id = 'workspace-modal';
        overlay.className = 'modal-overlay';

        var card = document.createElement('div');
        card.className = 'modal-card workspace-modal-card';

        var header = document.createElement('div');
        header.className = 'modal-header';
        header.innerHTML =
            '<span class="modal-label">РАБОЧАЯ ЗОНА</span>' +
            '<button class="modal-close" id="ws-modal-close">&times;</button>';

        var body = document.createElement('div');
        body.className = 'workspace-body';

        var desc = document.createElement('p');
        desc.className = 'workspace-desc';
        desc.textContent = 'Укажи путь к проекту. NEXUS загрузит CLAUDE.md/NEXUS.md и будет использовать его как контекст.';

        var inputRow = document.createElement('div');
        inputRow.className = 'workspace-input-row';

        var input = document.createElement('input');
        input.type = 'text';
        input.className = 'workspace-input';
        input.placeholder = 'C:\\Users\\...\\project';
        if (_currentWorkingProject) input.value = _currentWorkingProject.path;

        var browseBtn = document.createElement('button');
        browseBtn.className = 'workspace-browse-btn';
        browseBtn.title = 'Выбрать в проводнике';
        browseBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/><line x1="12" y1="11" x2="12" y2="17"/><polyline points="9 14 12 11 15 14"/></svg>';

        var setBtn = document.createElement('button');
        setBtn.className = 'workspace-set-btn';
        setBtn.textContent = 'Задать';

        var clearBtn = document.createElement('button');
        clearBtn.className = 'workspace-clear-btn';
        clearBtn.textContent = 'Сбросить';
        if (!_currentWorkingProject) clearBtn.style.display = 'none';

        var statusEl = document.createElement('div');
        statusEl.className = 'workspace-status';

        inputRow.appendChild(input);
        inputRow.appendChild(browseBtn);
        inputRow.appendChild(setBtn);

        body.appendChild(desc);
        body.appendChild(inputRow);
        body.appendChild(clearBtn);
        body.appendChild(statusEl);

        card.appendChild(header);
        card.appendChild(body);
        overlay.appendChild(card);
        document.body.appendChild(overlay);

        function close() {
            overlay.remove();
        }

        overlay.addEventListener('click', function(e) {
            if (e.target === overlay) close();
        });
        header.querySelector('#ws-modal-close').addEventListener('click', close);

        input.addEventListener('keydown', function(e) {
            if (e.key === 'Enter') setBtn.click();
            if (e.key === 'Escape') close();
        });

        browseBtn.addEventListener('click', function() {
            browseBtn.disabled = true;
            statusEl.textContent = 'Открываю проводник...';
            statusEl.className = 'workspace-status';
            NexusAPI.post('/api/workspace/browse', {}).then(function(data) {
                browseBtn.disabled = false;
                if (data && data.path) {
                    input.value = data.path;
                    statusEl.textContent = '';
                    setBtn.click();
                } else {
                    statusEl.textContent = 'Отменено';
                    statusEl.className = 'workspace-status ws-warn';
                }
            }).catch(function(err) {
                browseBtn.disabled = false;
                statusEl.textContent = err.message || 'Ошибка';
                statusEl.className = 'workspace-status ws-error';
            });
        });

        setBtn.addEventListener('click', function() {
            var path = input.value.trim();
            if (!path) return;
            statusEl.textContent = 'Загрузка...';
            statusEl.className = 'workspace-status';
            NexusAPI.post('/api/workspace', { path: path }).then(function(data) {
                if (data && data.has_docs) {
                    _currentWorkingProject = data;
                    statusEl.textContent = 'CLAUDE.md загружен!';
                    statusEl.className = 'workspace-status ws-success';
                } else {
                    _currentWorkingProject = data;
                    statusEl.textContent = 'Папка задана (CLAUDE.md не найден)';
                    statusEl.className = 'workspace-status ws-warn';
                }
                _renderWorkspaceIndicator();
                setTimeout(close, 800);
            }).catch(function(err) {
                statusEl.textContent = err.message || 'Ошибка';
                statusEl.className = 'workspace-status ws-error';
            });
        });

        clearBtn.addEventListener('click', function() {
            NexusAPI.delete('/api/workspace').then(function() {
                _currentWorkingProject = null;
                _renderWorkspaceIndicator();
                close();
            }).catch(function(err) {
                statusEl.textContent = err.message || 'Ошибка';
                statusEl.className = 'workspace-status ws-error';
            });
        });

        setTimeout(function() { input.focus(); input.select(); }, 50);
    }

    function _updateWorkingProject(wp) {
        if (!_workingProjectEl) return;
        if (!wp) {
            if (_currentWorkingProject) {
                _currentWorkingProject = null;
                _renderWorkspaceIndicator();
            }
            return;
        }
        // Skip update if same project
        if (_currentWorkingProject && _currentWorkingProject.path === wp.path) return;
        _currentWorkingProject = wp;
        _renderWorkspaceIndicator();
    }

    function onDone(data) {
        _removeTyping();
        if (_chunkRafId) {
            cancelAnimationFrame(_chunkRafId);
            _chunkRafId = null;
        }
        if (_currentBotText && _agentResponseEl) {
            _renderMarkdown();
        }

        if (_agentResponseEl) {
            _agentResponseEl.classList.remove('streaming');
            _agentResponseEl.classList.add('message-complete');
        }
        _streamingStarted = false;
        _isStreaming = false;
        _markAllToolsDone();

        // Update working project indicator
        _updateWorkingProject(data ? data.working_project : null);

        // Enhance code blocks (hljs + copy buttons)
        if (_agentResponseEl) {
            var textEl = _agentResponseEl.querySelector('.agent-text');
            if (textEl) _enhanceCodeBlocks(textEl);
        }

        // Footer with stats + context bar
        if (_agentResponseEl && data) {
            var footerEl = _agentResponseEl.querySelector('.agent-footer');
            if (footerEl) {
                footerEl.innerHTML = '';
                var parts = [];
                if (data.model) parts.push(data.model);
                if (data.provider) parts.push(data.provider);
                if (data.total_tokens) parts.push(data.total_tokens.toLocaleString() + ' tok');
                if (parts.length > 0) {
                    var label = document.createElement('span');
                    label.textContent = parts.join(' \u00b7 ');
                    footerEl.appendChild(label);
                }
                if (typeof data.context_pct === 'number' && data.context_pct > 0) {
                    var pct = data.context_pct;
                    var ctxWrap = document.createElement('span');
                    ctxWrap.className = 'ctx-indicator';
                    ctxWrap.title = 'Context: ' + pct + '%';
                    var barOuter = document.createElement('span');
                    barOuter.className = 'ctx-bar';
                    var barFill = document.createElement('span');
                    barFill.className = 'ctx-bar-fill ' + (pct < 50 ? 'green' : pct < 80 ? 'yellow' : 'red');
                    barFill.style.width = pct + '%';
                    barOuter.appendChild(barFill);
                    var pctLabel = document.createElement('span');
                    pctLabel.className = 'ctx-pct';
                    pctLabel.textContent = 'ctx ' + pct + '%';
                    ctxWrap.appendChild(barOuter);
                    ctxWrap.appendChild(pctLabel);
                    footerEl.appendChild(ctxWrap);
                }
                if (footerEl.childNodes.length > 0) {
                    footerEl.classList.add('agent-footer-visible');
                }
            }
            // TTS button
            if (_currentBotText) {
                var textEl2 = _agentResponseEl.querySelector('.agent-text');
                if (textEl2) _addTtsButton(textEl2, _currentBotText);
            }
        }

        _agentResponseEl = null;
        _updateSendButton();
        _showActions();
        if (data && data.session_id) {
            _currentSessionId = data.session_id;
            _loadSessions();
        }
        if (_inputEl) _inputEl.focus();
    }

    function onSessionNamed(data) {
        if (!_sessionsListEl || !data || !data.session_id) return;
        var item = _sessionsListEl.querySelector('[data-id="' + data.session_id + '"]');
        if (item) {
            var nameEl = item.querySelector('.session-item-name');
            if (nameEl) nameEl.textContent = data.name || 'Новый чат';
        }
    }

    function onError(msg) {
        _removeTyping();
        _isStreaming = false;
        _agentResponseEl = null;
        _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;

        var errEl = document.createElement('div');
        errEl.className = 'message bot';
        var errSpan = document.createElement('span');
        errSpan.className = 'text-red';
        errSpan.textContent = 'Error: ' + (msg || 'Connection lost');
        errEl.appendChild(errSpan);
        if (_lastUserMessage) {
            var retryBtn = document.createElement('button');
            retryBtn.className = 'retry-btn';
            retryBtn.textContent = 'Повторить';
            retryBtn.addEventListener('click', function() {
                errEl.remove();
                var lastMsg = _lastUserMessage;
                var lastSession = _currentSessionId;
                _showTyping();
                _isStreaming = true;
                _currentBotText = '';
                _agentResponseEl = null;
                _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;
                _updateSendButton();
                NexusAPI.sendMessage(lastMsg, lastSession);
            });
            errEl.appendChild(retryBtn);
        }
        _messagesEl.appendChild(errEl);
        _updateSendButton();
        _showActions();
        _scrollToBottom();
    }

    function onNotification(text) {
        var el = document.createElement('div');
        el.className = 'message bot notification-in-chat';
        el.textContent = text;
        if (_messagesEl) {
            _messagesEl.appendChild(el);
            _scrollToBottom();
        }
    }

    // ── Actions ───────────────────────────────────────────────────

    function _showActions() {
        _actionsEl.innerHTML = '';
        _actionsEl.style.display = 'flex';

        var continueBtn = document.createElement('button');
        continueBtn.className = 'action-btn';
        continueBtn.textContent = '\u25b6 Продолжить';
        continueBtn.addEventListener('click', function() {
            _hideActions();
            _inputEl.value = 'Продолжи';
            sendMessage();
        });

        var retryBtn = document.createElement('button');
        retryBtn.className = 'action-btn';
        retryBtn.textContent = '\u21bb Повторить';
        retryBtn.addEventListener('click', function() {
            if (_lastUserMessage) {
                _hideActions();
                _inputEl.value = _lastUserMessage;
                sendMessage();
            }
        });

        _actionsEl.appendChild(continueBtn);
        _actionsEl.appendChild(retryBtn);
    }

    function _hideActions() {
        _actionsEl.style.display = 'none';
        _actionsEl.innerHTML = '';
    }

    function _showStopButton() {
        _actionsEl.innerHTML = '';
        _actionsEl.style.display = 'flex';
        var stopBtn = document.createElement('button');
        stopBtn.className = 'action-btn stop-btn';
        stopBtn.textContent = '\u23f9 Стоп';
        stopBtn.addEventListener('click', function() {
            NexusAPI.cancelMessage();
        });
        _actionsEl.appendChild(stopBtn);
    }

    function _updateSendButton() {
        if (_isStreaming) {
            _sendBtn.disabled = true;
            _showStopButton();
        } else {
            _sendBtn.disabled = false;
        }
    }

    function _scrollToBottom() {
        if (!_messagesEl) return;
        var threshold = 100;
        var isNearBottom = _messagesEl.scrollHeight - _messagesEl.scrollTop - _messagesEl.clientHeight < threshold;
        if (isNearBottom || _isStreaming) {
            requestAnimationFrame(function() {
                _messagesEl.scrollTop = _messagesEl.scrollHeight;
            });
        }
    }

    // ── Voice recording ───────────────────────────────────────────

    function _toggleRecording() {
        if (_isStreaming) return;
        if (_isRecording) _stopRecording();
        else _startRecording();
    }

    function _startWaveformAnimation() {
        if (!_analyser) return;
        var data = new Uint8Array(_analyser.frequencyBinCount);
        function tick() {
            _animFrameId = requestAnimationFrame(tick);
            _analyser.getByteFrequencyData(data);
            var step = Math.floor(data.length / _waveformBars.length);
            for (var i = 0; i < _waveformBars.length; i++) {
                var val = data[i * step] / 255;
                _waveformBars[i].style.transform = 'scaleY(' + Math.max(0.15, val) + ')';
            }
        }
        tick();
    }

    function _stopWaveformAnimation() {
        if (_animFrameId) { cancelAnimationFrame(_animFrameId); _animFrameId = null; }
        _waveformBars.forEach(function(bar) { bar.style.transform = 'scaleY(0.15)'; });
        _waveformEl.classList.add('hidden');
    }

    function _micError(msg) {
        _micBtn.classList.remove('recording', 'transcribing');
        _micBtn.classList.add('mic-error');
        _micBtn.title = msg;
        setTimeout(function() {
            _micBtn.classList.remove('mic-error');
            _micBtn.title = 'Голосовой ввод';
        }, 2000);
    }

    function _showMicHint(text) {
        var hint = document.createElement('span');
        hint.className = 'mic-hint';
        hint.textContent = text;
        _waveformEl.parentNode.insertBefore(hint, _waveformEl.nextSibling);
        setTimeout(function() {
            hint.classList.add('mic-hint-fade');
            setTimeout(function() { if (hint.parentNode) hint.parentNode.removeChild(hint); }, 400);
        }, 1800);
    }

    function _startRecording() {
        if (_micStarting) return;
        _micStarting = true;
        navigator.mediaDevices.getUserMedia({ audio: true }).then(function(stream) {
            _audioChunks = [];
            var mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
            _mediaRecorder = new MediaRecorder(stream, { mimeType: mimeType });

            _mediaRecorder.addEventListener('dataavailable', function(e) {
                if (e.data.size > 0) _audioChunks.push(e.data);
            });
            _mediaRecorder.addEventListener('error', function() {
                _stopRecording();
                _micError('Ошибка записи');
            });
            _mediaRecorder.addEventListener('stop', function() {
                stream.getTracks().forEach(function(t) { t.stop(); });
                _stopWaveformAnimation();
                if (_audioContext) { _audioContext.close(); _audioContext = null; _analyser = null; }
                if (_audioChunks.length === 0) return;
                _sendVoice(new Blob(_audioChunks, { type: mimeType }));
            });

            try {
                _audioContext = new (window.AudioContext || window.webkitAudioContext)();
                _analyser = _audioContext.createAnalyser();
                _analyser.fftSize = 128;
                _audioContext.createMediaStreamSource(stream).connect(_analyser);
                _waveformEl.classList.remove('hidden');
                _startWaveformAnimation();
            } catch (e) { /* not critical */ }

            _mediaRecorder.start();
            _isRecording = true;
            _micStarting = false;
            _micBtn.classList.add('recording');
        }).catch(function(err) {
            _micStarting = false;
            _micError('Нет доступа к микрофону');
        });
    }

    function _stopRecording() {
        if (_mediaRecorder && _mediaRecorder.state !== 'inactive') _mediaRecorder.stop();
        _isRecording = false;
        _micBtn.classList.remove('recording');
        _micBtn.classList.add('transcribing');
    }

    function _sendVoice(blob) {
        var formData = new FormData();
        formData.append('file', blob, 'voice.webm');
        NexusAPI.postForm('/api/voice', formData)
            .then(function(data) {
                _micBtn.classList.remove('transcribing');
                if (data.text && data.text.trim()) {
                    _inputEl.value = data.text;
                    _autoResize();
                    _inputEl.focus();
                } else {
                    _showMicHint('Не распознано');
                }
            })
            .catch(function() { _micError('Ошибка распознавания'); });
    }

    // ── Image upload ──────────────────────────────────────────────

    function _onImageSelected() {
        var file = _imgInput.files[0];
        if (!file) return;
        _pendingImage = file;
        _imgPreviewEl.innerHTML = '';
        _imgPreviewEl.classList.remove('hidden');
        var img = document.createElement('img');
        img.src = URL.createObjectURL(file);
        img.className = 'img-preview-thumb';
        var removeBtn = document.createElement('button');
        removeBtn.className = 'img-preview-remove';
        removeBtn.textContent = '×';
        removeBtn.title = 'Убрать изображение';
        removeBtn.addEventListener('click', _clearImagePreview);
        _imgPreviewEl.appendChild(img);
        _imgPreviewEl.appendChild(removeBtn);
        _imgInput.value = '';
    }

    function _clearImagePreview() {
        _pendingImage = null;
        _imgPreviewEl.classList.add('hidden');
        _imgPreviewEl.innerHTML = '';
    }

    // ── TTS ───────────────────────────────────────────────────────

    var _SPEAKER_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>';
    var _WAVE_HTML = '<span class="tts-wave"><span></span><span></span><span></span></span>';

    function _addTtsButton(bubble, text) {
        var btn = document.createElement('button');
        btn.className = 'tts-btn';
        btn.title = 'Озвучить';
        btn.innerHTML = _SPEAKER_SVG;
        btn.addEventListener('click', function() { _playTts(text, btn); });
        bubble.appendChild(btn);
    }

    function _stopCurrentAudio() {
        // Stop stream queue if active
        if (_ttsQueue && _ttsQueue.length) {
            _ttsQueue.forEach(function(url) { URL.revokeObjectURL(url); });
            _ttsQueue = [];
            _ttsPlaying = false;
            _ttsBtn = null;
        }
        if (_currentAudio) {
            _currentAudio.pause();
            if (_currentTtsBtn) { _setTtsBtnState(_currentTtsBtn, 'idle'); _currentTtsBtn = null; }
            _currentAudio = null;
        }
    }

    function _setTtsBtnState(btn, state) {
        btn.classList.remove('loading', 'playing');
        if (state === 'loading') {
            btn.disabled = true;
            btn.innerHTML = '<span class="tts-spinner"></span>';
            btn.classList.add('loading');
            btn.title = 'Загрузка...';
        } else if (state === 'playing') {
            btn.disabled = false;
            btn.innerHTML = _WAVE_HTML;
            btn.classList.add('playing');
            btn.title = 'Остановить';
        } else {
            btn.disabled = false;
            btn.innerHTML = _SPEAKER_SVG;
            btn.title = 'Озвучить';
        }
    }

    function _playTts(text, btn) {
        if (btn.classList.contains('playing')) { _stopCurrentAudio(); _setTtsBtnState(btn, 'idle'); return; }
        _stopCurrentAudio();
        _setTtsBtnState(btn, 'loading');

        if (text.length >= 100) {
            _playTtsStream(text, btn);
            return;
        }

        var headers = {};
        var token = NexusAPI.getToken();
        if (token) headers['Authorization'] = 'Bearer ' + token;
        headers['Content-Type'] = 'application/json';

        fetch('/api/voice/tts', { method: 'POST', headers: headers, body: JSON.stringify({ text: text }) })
            .then(function(resp) { if (!resp.ok) throw new Error('TTS failed'); return resp.blob(); })
            .then(function(blob) {
                var url = URL.createObjectURL(blob);
                var audio = new Audio(url);
                _currentAudio = audio;
                _currentTtsBtn = btn;
                audio.addEventListener('error', function() {
                    URL.revokeObjectURL(url);
                    if (_currentAudio === audio) { _currentAudio = null; _currentTtsBtn = null; }
                    _setTtsBtnState(btn, 'idle');
                });
                audio.addEventListener('ended', function() {
                    URL.revokeObjectURL(url);
                    if (_currentAudio === audio) { _currentAudio = null; _currentTtsBtn = null; }
                    _setTtsBtnState(btn, 'idle');
                });
                _setTtsBtnState(btn, 'playing');
                audio.play().catch(function() {
                    URL.revokeObjectURL(url);
                    if (_currentAudio === audio) { _currentAudio = null; _currentTtsBtn = null; }
                    _setTtsBtnState(btn, 'idle');
                });
            })
            .catch(function() { _currentAudio = null; _setTtsBtnState(btn, 'idle'); });
    }

    var _ttsQueue = [];
    var _ttsPlaying = false;
    var _ttsBtn = null;

    function _playTtsStream(text, btn) {
        _ttsQueue = [];
        _ttsPlaying = false;
        _ttsBtn = btn;

        var headers = { 'Content-Type': 'application/json' };
        var token = NexusAPI.getToken();
        if (token) headers['Authorization'] = 'Bearer ' + token;

        fetch('/api/tts/stream', { method: 'POST', headers: headers, body: JSON.stringify({ text: text }) })
            .then(function(resp) {
                if (!resp.ok) throw new Error('TTS stream failed');
                var reader = resp.body.getReader();
                var decoder = new TextDecoder();
                var buffer = '';

                function read() {
                    reader.read().then(function(result) {
                        if (result.done) return;
                        buffer += decoder.decode(result.value, { stream: true });
                        var lines = buffer.split('\n');
                        buffer = lines.pop();
                        lines.forEach(function(line) {
                            if (!line.startsWith('data: ')) return;
                            var data = line.substring(6);
                            if (data === '[DONE]') return;
                            try {
                                var parsed = JSON.parse(data);
                                if (parsed.audio) {
                                    var bytes = atob(parsed.audio);
                                    var arr = new Uint8Array(bytes.length);
                                    for (var i = 0; i < bytes.length; i++) arr[i] = bytes.charCodeAt(i);
                                    var blob = new Blob([arr], { type: 'audio/mpeg' });
                                    _ttsQueue.push(URL.createObjectURL(blob));
                                    if (!_ttsPlaying) _playNextTtsChunk();
                                }
                            } catch(e) {}
                        });
                        read();
                    }).catch(function() { _finishTtsStream(); });
                }
                _setTtsBtnState(btn, 'playing');
                read();
            })
            .catch(function() { _setTtsBtnState(btn, 'idle'); });
    }

    function _playNextTtsChunk() {
        if (!_ttsQueue.length) { _finishTtsStream(); return; }
        if (_currentTtsBtn && !_currentTtsBtn.classList.contains('playing')) { _finishTtsStream(); return; }

        var url = _ttsQueue.shift();
        _ttsPlaying = true;
        var audio = new Audio(url);
        _currentAudio = audio;
        _currentTtsBtn = _ttsBtn;

        audio.addEventListener('ended', function() {
            URL.revokeObjectURL(url);
            _ttsPlaying = false;
            if (_ttsBtn && _ttsBtn.classList.contains('playing')) {
                _playNextTtsChunk();
            } else {
                _finishTtsStream();
            }
        });
        audio.addEventListener('error', function() {
            URL.revokeObjectURL(url);
            _ttsPlaying = false;
            _playNextTtsChunk();
        });
        audio.play().catch(function() { URL.revokeObjectURL(url); _playNextTtsChunk(); });
    }

    function _finishTtsStream() {
        _ttsQueue.forEach(function(url) { URL.revokeObjectURL(url); });
        _ttsQueue = [];
        _ttsPlaying = false;
        _currentAudio = null;
        if (_ttsBtn) { _setTtsBtnState(_ttsBtn, 'idle'); _ttsBtn = null; }
        _currentTtsBtn = null;
    }

    // ── Tool results ──────────────────────────────────────────────

    function _extractToolSummary(toolName, result) {
        if (!result || result === '(no output)') return 'Готово';
        if (result.startsWith('Error')) return ('Ошибка: ' + result.split('\n')[0]).slice(0, 120);
        if (result.startsWith('DANGEROUS')) return '';
        return result.split('\n')[0].slice(0, 120);
    }

    function _buildDangerousApproval(data) {
        var match = /DANGEROUS COMMAND DETECTED:\s*(.+)/.exec(data.result || '');
        var cmd = match ? match[1].trim() : data.name;

        var wrap = document.createElement('div');
        wrap.className = 'dangerous-approval';

        var label = document.createElement('div');
        label.className = 'dangerous-label';
        label.textContent = 'Опасная команда:';

        var cmdEl = document.createElement('code');
        cmdEl.className = 'dangerous-cmd';
        cmdEl.textContent = cmd;

        var btns = document.createElement('div');
        btns.className = 'dangerous-buttons';

        var approveBtn = document.createElement('button');
        approveBtn.className = 'dangerous-btn approve';
        approveBtn.textContent = 'Подтвердить';
        approveBtn.addEventListener('click', function() {
            var status = document.createElement('span');
            status.className = 'dangerous-status approved';
            status.textContent = 'Подтверждено';
            btns.replaceWith(status);
            _isStreaming = true;
            _updateSendButton();
            NexusAPI.sendMessage('Да, выполни', _currentSessionId);
        });

        var denyBtn = document.createElement('button');
        denyBtn.className = 'dangerous-btn deny';
        denyBtn.textContent = 'Отменить';
        denyBtn.addEventListener('click', function() {
            var status = document.createElement('span');
            status.className = 'dangerous-status denied';
            status.textContent = 'Отменено';
            btns.replaceWith(status);
            _isStreaming = true;
            _updateSendButton();
            NexusAPI.sendMessage('Отмена, не выполняй', _currentSessionId);
        });

        btns.appendChild(approveBtn);
        btns.appendChild(denyBtn);
        wrap.appendChild(label);
        wrap.appendChild(cmdEl);
        wrap.appendChild(btns);
        return wrap;
    }

    function onToolResult(dataStr) {
        var data;
        try { data = JSON.parse(dataStr); } catch(e) { return; }

        var resp = _getOrCreateAgentResponse();
        var container = resp.querySelector('.agent-tools-container');
        if (!container) return;

        var escapedName = CSS.escape(data.name);
        var cards = container.querySelectorAll('.tool-card[data-tool="' + escapedName + '"]');
        var card = cards.length ? cards[cards.length - 1] : null;

        if (card) {
            card.classList.remove('tool-card-active');
            card.classList.add('tool-card-done');
            var spinner = card.querySelector('.tool-card-spinner');
            if (spinner) {
                spinner.innerHTML = data.is_error
                    ? '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>'
                    : '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
                spinner.className = data.is_error ? 'tool-card-error' : 'tool-card-check';
            }
        }

        var resultEl = document.createElement('div');
        resultEl.className = 'tool-result';

        if (data.is_dangerous) {
            resultEl.classList.add('tool-result-dangerous');
            resultEl.appendChild(_buildDangerousApproval(data));
        } else if (data.is_error) {
            resultEl.classList.add('tool-result-error');
            resultEl.textContent = _extractToolSummary(data.name, data.result);
        } else {
            var summary = _extractToolSummary(data.name, data.result);
            resultEl.textContent = summary;
            if (data.full_length > 200) {
                resultEl.classList.add('tool-result-expandable');
                resultEl.addEventListener('click', function() {
                    resultEl.classList.toggle('tool-result-expanded');
                });
            }
        }

        if (card) {
            card.after(resultEl);
        } else {
            container.appendChild(resultEl);
        }
        _scrollToBottom();
    }

    // ── Quick actions & clear ─────────────────────────────────────

    function sendQuickAction(text) {
        if (_isStreaming || !_messagesEl) return;
        _lastUserMessage = text;
        _hideActions();
        _addUserBubble(text);
        _showTyping();
        _isStreaming = true;
        _currentBotText = '';
        _agentResponseEl = null;
        _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;
        _updateSendButton();
        NexusAPI.sendMessage(text, _currentSessionId);
    }

    function clearChat() {
        if (_messagesEl) _messagesEl.innerHTML = '';
        _currentBotText = '';
        _agentResponseEl = null;
        _activeToolCards = []; _toolCounts = {}; _toolSummaryEl = null;
        _planEl = null;
        _parallelPlanEl = null;
        _isStreaming = false;
        _currentSessionId = null;
        _hideActions();
        _clearImagePreview();
        if (_sendBtn) _sendBtn.disabled = false;
    }

    function showLogs() {
        if (!_logsViewEl || !_messagesEl) return;
        _logsActive = true;
        _messagesEl.style.display = 'none';
        _logsViewEl.style.display = 'flex';
        if (_logsBtn) _logsBtn.classList.add('active');
        if (window.NexusLogs) {
            NexusLogs.injectStyles();
            _logsViewEl.innerHTML = NexusLogs.render();
            NexusLogs.init();
        }
    }

    function showChat() {
        if (!_logsViewEl || !_messagesEl) return;
        _logsActive = false;
        _logsViewEl.style.display = 'none';
        _messagesEl.style.display = '';
        if (_logsBtn) _logsBtn.classList.remove('active');
    }

    return {
        render: render, onChunk: onChunk, onTool: onTool, onClaudeTool: onClaudeTool, onToolDone: onToolDone,
        onToolResult: onToolResult,
        onDone: onDone, onError: onError, onNotification: onNotification,
        onPlan: onPlan, onPlanStep: onPlanStep, onPlanComplete: onPlanComplete,
        onParallelPlan: onParallelPlan, onSubagentEvent: onSubagentEvent,
        onParallelPlanComplete: onParallelPlanComplete, onSessionNamed: onSessionNamed,
        sendMessage: sendMessage, sendQuickAction: sendQuickAction, clearChat: clearChat,
        showLogs: showLogs, showChat: showChat,
    };
})();
