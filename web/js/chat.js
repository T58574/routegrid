window.NexusChat = (function() {
    const TOOL_STATUS = {
        "web_search": "🔍 Ищу в интернете...",
        "fetch_webpage": "🌐 Читаю страницу...",
        "execute_python": "🐍 Выполняю код...",
        "execute_shell": "💻 Выполняю команду...",
        "take_screenshot": "📸 Делаю скриншот...",
        "get_weather": "🌤 Проверяю погоду...",
        "get_exchange_rate": "💱 Проверяю курс...",
        "get_news": "📰 Ищу новости...",
        "open_application": "🚀 Запускаю приложение...",
        "close_application": "❌ Закрываю приложение...",
        "get_system_info": "📊 Проверяю систему...",
        "list_running_apps": "📋 Список процессов...",
        "git_command": "📦 Git...",
        "create_file": "📄 Создаю файл...",
        "create_folder": "📁 Создаю папку...",
        "delete_file": "🗑 Удаляю файл...",
        "delete_folder": "🗑 Удаляю папку...",
        "rename": "✏ Переименовываю...",
        "copy_file": "📋 Копирую файл...",
        "list_directory": "📂 Список файлов...",
        "list_windows": "🖥 Список окон...",
        "focus_window": "🖥 Активирую окно...",
        "minimize_window": "⬇ Сворачиваю окно...",
        "maximize_window": "⬆ Разворачиваю окно...",
        "close_window": "❌ Закрываю окно...",
        "move_window": "↩ Перемещаю окно...",
        "set_volume": "🔊 Устанавливаю громкость...",
        "get_volume": "🔊 Проверяю громкость...",
        "set_mute": "🔇 Переключаю звук...",
        "create_note": "📝 Создаю заметку...",
        "list_notes": "📝 Список заметок...",
        "toggle_note": "✅ Отмечаю заметку...",
        "delete_note": "🗑 Удаляю заметку...",
        "create_reminder": "⏰ Создаю напоминание...",
        "list_reminders": "⏰ Список напоминаний...",
        "delete_reminder": "🗑 Удаляю напоминание...",
        "auto_continue": "🧠 Думаю...",
        "manage_feed": "📡 Управление фидами...",
        "check_feed_now": "📡 Проверка фида...",
    };

    let _messagesEl = null;
    let _inputEl = null;
    let _sendBtn = null;
    let _micBtn = null;
    let _imgBtn = null;
    let _imgInput = null;
    let _imgPreviewEl = null;
    let _pendingImage = null;
    let _isStreaming = false;
    let _isRecording = false;
    let _mediaRecorder = null;
    let _audioChunks = [];
    let _currentBotBubble = null;
    let _currentBotText = '';
    let _currentToolStatus = null;
    let _planEl = null;
    let _parallelPlanEl = null;
    let _lastUserMessage = '';
    let _actionsEl = null;
    let _currentAudio = null;
    let _currentTtsBtn = null;
    let _audioContext = null;
    let _analyser = null;
    let _waveformEl = null;
    let _waveformBars = [];
    let _animFrameId = null;
    let _micStarting = false;

    function render(container) {
        // Build chat HTML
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

        chatContainer.appendChild(_messagesEl);
        chatContainer.appendChild(_actionsEl);
        chatContainer.appendChild(_imgPreviewEl);
        chatContainer.appendChild(inputArea);
        container.appendChild(chatContainer);

        // Event listeners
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

        // Focus input
        _inputEl.focus();
    }

    function _autoResize() {
        _inputEl.style.height = 'auto';
        _inputEl.style.height = Math.min(_inputEl.scrollHeight, 120) + 'px';
    }

    function sendMessage() {
        if (_isStreaming) return;
        const text = _inputEl.value.trim();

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
        _currentBotBubble = null;
        _updateSendButton();

        NexusAPI.sendMessage(text);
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
        _currentBotBubble = null;
        _updateSendButton();

        var formData = new FormData();
        formData.append('file', file);
        if (caption) formData.append('caption', caption);

        NexusAPI.postForm('/api/chat/image', formData)
            .then(function(data) {
                _removeTyping();
                _removeToolStatus();
                _isStreaming = false;
                _currentBotBubble = null;
                if (data.response) {
                    var bubble = _addBotBubble();
                    try {
                        bubble.innerHTML = DOMPurify.sanitize(marked.parse(data.response, { breaks: true, gfm: true }));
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

    function _addUserBubble(text) {
        const msg = document.createElement('div');
        msg.className = 'message user';
        msg.textContent = text;
        _messagesEl.appendChild(msg);
        _scrollToBottom();
    }

    function _addUserImageBubble(file, caption) {
        const msg = document.createElement('div');
        msg.className = 'message user';
        const img = document.createElement('img');
        img.src = URL.createObjectURL(file);
        img.className = 'chat-image';
        msg.appendChild(img);
        if (caption) {
            const cap = document.createElement('div');
            cap.style.marginTop = '6px';
            cap.textContent = caption;
            msg.appendChild(cap);
        }
        _messagesEl.appendChild(msg);
        _scrollToBottom();
    }

    function _addBotBubble() {
        _removeTyping();
        const msg = document.createElement('div');
        msg.className = 'message bot';
        _messagesEl.appendChild(msg);
        _currentBotBubble = msg;
        _scrollToBottom();
        return msg;
    }

    function _showTyping() {
        _removeTyping();
        const el = document.createElement('div');
        el.className = 'message bot typing-msg';
        el.innerHTML = '<span class="typing-cursor"></span>';
        _messagesEl.appendChild(el);
        _scrollToBottom();
    }

    function _removeTyping() {
        const el = _messagesEl.querySelector('.typing-msg');
        if (el) el.remove();
    }

    function _showToolStatus(toolName) {
        _removeToolStatus();
        const label = TOOL_STATUS[toolName] || '⚙ ' + toolName + '...';
        const el = document.createElement('div');
        el.className = 'tool-status';
        el.textContent = label;
        _messagesEl.appendChild(el);
        _currentToolStatus = el;
        _scrollToBottom();
    }

    function _removeToolStatus() {
        if (_currentToolStatus) {
            _currentToolStatus.remove();
            _currentToolStatus = null;
        }
    }

    function _showActions() {
        _actionsEl.innerHTML = '';
        _actionsEl.style.display = 'flex';

        const continueBtn = document.createElement('button');
        continueBtn.className = 'action-btn';
        continueBtn.textContent = '▶️ Продолжить';
        continueBtn.addEventListener('click', function() {
            _hideActions();
            _inputEl.value = 'Продолжи';
            sendMessage();
        });

        const retryBtn = document.createElement('button');
        retryBtn.className = 'action-btn';
        retryBtn.textContent = '🔄 Повторить';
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
        const stopBtn = document.createElement('button');
        stopBtn.className = 'action-btn stop-btn';
        stopBtn.textContent = '⏹ Стоп';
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
        const threshold = 100;
        const isNearBottom = _messagesEl.scrollHeight - _messagesEl.scrollTop - _messagesEl.clientHeight < threshold;
        if (isNearBottom || _isStreaming) {
            requestAnimationFrame(function() {
                _messagesEl.scrollTop = _messagesEl.scrollHeight;
            });
        }
    }

    // WebSocket callbacks (called from app.js)
    function onChunk(text) {
        if (!_currentBotBubble) _addBotBubble();
        _currentBotText += text;
        try {
            _currentBotBubble.innerHTML = DOMPurify.sanitize(marked.parse(_currentBotText, { breaks: true, gfm: true }));
        } catch(e) {
            _currentBotBubble.textContent = _currentBotText;
        }
        _scrollToBottom();
    }

    function onTool(toolName) {
        _removeTyping();
        _showToolStatus(toolName);
    }

    function onDone() {
        _removeTyping();
        _removeToolStatus();
        _isStreaming = false;
        if (_currentBotBubble && _currentBotText) {
            _addTtsButton(_currentBotBubble, _currentBotText);
        }
        _currentBotBubble = null;
        _updateSendButton();
        _showActions();
        if (_inputEl) _inputEl.focus();
    }

    function onError(msg) {
        _removeTyping();
        _removeToolStatus();
        _isStreaming = false;
        _currentBotBubble = null;

        const errEl = document.createElement('div');
        errEl.className = 'message bot';
        const errSpan = document.createElement('span');
        errSpan.className = 'text-red';
        errSpan.textContent = 'Error: ' + (msg || 'Connection lost');
        errEl.appendChild(errSpan);
        _messagesEl.appendChild(errEl);
        _updateSendButton();
        _showActions();
        _scrollToBottom();
    }

    // ── Voice recording ───────────────────────────────────────────
    function _toggleRecording() {
        if (_isStreaming) return;
        if (_isRecording) {
            _stopRecording();
        } else {
            _startRecording();
        }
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
                var height = Math.max(0.15, val);
                _waveformBars[i].style.transform = 'scaleY(' + height + ')';
            }
        }
        tick();
    }

    function _stopWaveformAnimation() {
        if (_animFrameId) {
            cancelAnimationFrame(_animFrameId);
            _animFrameId = null;
        }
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
                var blob = new Blob(_audioChunks, { type: mimeType });
                _sendVoice(blob);
            });

            // Web Audio API waveform
            try {
                _audioContext = new (window.AudioContext || window.webkitAudioContext)();
                _analyser = _audioContext.createAnalyser();
                _analyser.fftSize = 128;
                var source = _audioContext.createMediaStreamSource(stream);
                source.connect(_analyser);
                _waveformEl.classList.remove('hidden');
                _startWaveformAnimation();
            } catch (e) {
                // Waveform not critical — continue without it
            }

            _mediaRecorder.start();
            _isRecording = true;
            _micStarting = false;
            _micBtn.classList.add('recording');
        }).catch(function(err) {
            _micStarting = false;
            console.error('Mic access denied:', err);
            _micError('Нет доступа к микрофону');
        });
    }

    function _stopRecording() {
        if (_mediaRecorder && _mediaRecorder.state !== 'inactive') {
            _mediaRecorder.stop();
        }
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
            .catch(function(err) {
                console.error('Voice transcription error:', err);
                _micError('Ошибка распознавания');
            });
    }

    // ── Image upload ───────────────────────────────────────────────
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

    // ── TTS ────────────────────────────────────────────────────────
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
        if (_currentAudio) {
            _currentAudio.pause();
            if (_currentTtsBtn) {
                _setTtsBtnState(_currentTtsBtn, 'idle');
                _currentTtsBtn = null;
            }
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
        if (btn.classList.contains('playing')) {
            _stopCurrentAudio();
            _setTtsBtnState(btn, 'idle');
            return;
        }

        // Stop any other playing audio
        _stopCurrentAudio();

        _setTtsBtnState(btn, 'loading');

        var headers = {};
        var token = NexusAPI.getToken();
        if (token) headers['Authorization'] = 'Bearer ' + token;
        headers['Content-Type'] = 'application/json';

        fetch('/api/voice/tts', {
            method: 'POST',
            headers: headers,
            body: JSON.stringify({ text: text }),
        })
            .then(function(resp) {
                if (!resp.ok) throw new Error('TTS failed');
                return resp.blob();
            })
            .then(function(blob) {
                var url = URL.createObjectURL(blob);
                var audio = new Audio(url);
                _currentAudio = audio;
                _currentTtsBtn = btn;
                audio.addEventListener('error', function() {
                    URL.revokeObjectURL(url);
                    if (_currentAudio === audio) { _currentAudio = null; _currentTtsBtn = null; }
                    _setTtsBtnState(btn, 'idle');
                    console.error('TTS audio decode error');
                });
                audio.addEventListener('ended', function() {
                    URL.revokeObjectURL(url);
                    if (_currentAudio === audio) { _currentAudio = null; _currentTtsBtn = null; }
                    _setTtsBtnState(btn, 'idle');
                });
                _setTtsBtnState(btn, 'playing');
                audio.play().catch(function(e) {
                    URL.revokeObjectURL(url);
                    if (_currentAudio === audio) { _currentAudio = null; _currentTtsBtn = null; }
                    _setTtsBtnState(btn, 'idle');
                    console.error('TTS play error:', e);
                });
            })
            .catch(function(err) {
                _currentAudio = null;
                _setTtsBtnState(btn, 'idle');
                console.error('TTS error:', err);
            });
    }

    // ── Plan rendering ─────────────────────────────────────────────
    function _escapeHTML(str) {
        var el = document.createElement('span');
        el.textContent = str;
        return el.innerHTML;
    }

    function _renderPlanHTML(plan) {
        var icons = {pending: '○', in_progress: '◉', completed: '✓', failed: '✗'};
        var validStatuses = ['pending', 'in_progress', 'completed', 'failed'];
        var html = '<div class="plan-header">Plan</div>';
        html += '<div class="plan-steps">';
        for (var i = 0; i < plan.steps.length; i++) {
            var s = plan.steps[i];
            var status = validStatuses.indexOf(s.status) !== -1 ? s.status : 'pending';
            var icon = icons[status] || '○';
            var cls = 'plan-step plan-step-' + status;
            html += '<div class="' + cls + '">';
            html += '<span class="plan-step-icon">' + icon + '</span>';
            html += '<span class="plan-step-text">' + _escapeHTML(s.description) + '</span>';
            html += '</div>';
        }
        html += '</div>';
        return html;
    }

    function onPlan(dataStr) {
        _removeTyping();
        try { var plan = JSON.parse(dataStr); } catch(e) { return; }
        _planEl = document.createElement('div');
        _planEl.className = 'plan-panel';
        _planEl.innerHTML = _renderPlanHTML(plan);
        _messagesEl.appendChild(_planEl);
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

    // ── Parallel plan rendering ──────────────────────────────────────
    function _renderParallelPlanHTML(plan) {
        var icons = {pending: '○', in_progress: '◉', completed: '✓', failed: '✗'};
        var validStatuses = ['pending', 'in_progress', 'completed', 'failed'];
        var html = '<div class="plan-header">Parallel Execution</div>';
        html += '<div class="parallel-lanes">';
        for (var gi = 0; gi < plan.groups.length; gi++) {
            var group = plan.groups[gi];
            if (plan.groups.length > 1) {
                html += '<div class="parallel-group-label">Group ' + group.id + '</div>';
            }
            for (var si = 0; si < group.steps.length; si++) {
                var step = group.steps[si];
                var status = validStatuses.indexOf(step.status) !== -1 ? step.status : 'pending';
                var icon = icons[status] || '○';
                var cls = 'parallel-lane parallel-lane-' + status;
                html += '<div class="' + cls + '" data-step-id="' + step.id + '">';
                html += '<span class="plan-step-icon">' + icon + '</span>';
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
        _parallelPlanEl = document.createElement('div');
        _parallelPlanEl.className = 'plan-panel';
        _parallelPlanEl.innerHTML = _renderParallelPlanHTML(plan);
        _messagesEl.appendChild(_parallelPlanEl);
        _scrollToBottom();
    }

    function onSubagentEvent(dataStr) {
        if (!_parallelPlanEl) return;
        try { var event = JSON.parse(dataStr); } catch(e) { return; }
        var stepId = event.step_id;
        if (!stepId) return;

        var lane = _parallelPlanEl.querySelector('[data-step-id="' + stepId + '"]');
        if (!lane) return;

        if (event.type === 'subagent_start') {
            lane.className = 'parallel-lane parallel-lane-running';
            lane.querySelector('.plan-step-icon').textContent = '◉';
        } else if (event.type === 'subagent_tool') {
            var toolEl = lane.querySelector('.parallel-lane-tool');
            if (toolEl && event.tool) {
                toolEl.textContent = '⚙ ' + event.tool;
            }
        } else if (event.type === 'subagent_complete') {
            lane.className = 'parallel-lane parallel-lane-completed';
            lane.querySelector('.plan-step-icon').textContent = '✓';
            var toolEl2 = lane.querySelector('.parallel-lane-tool');
            if (toolEl2) toolEl2.textContent = '';
        } else if (event.type === 'subagent_error') {
            lane.className = 'parallel-lane parallel-lane-failed';
            lane.querySelector('.plan-step-icon').textContent = '✗';
            var toolEl3 = lane.querySelector('.parallel-lane-tool');
            if (toolEl3) toolEl3.textContent = event.error || 'error';
        }
        _scrollToBottom();
    }

    function onParallelPlanComplete(dataStr) {
        if (!_parallelPlanEl) return;
        _parallelPlanEl.classList.add('plan-complete');
        _parallelPlanEl = null;
        _scrollToBottom();
    }

    // ── Notification in chat ───────────────────────────────────────
    function onNotification(text) {
        var el = document.createElement('div');
        el.className = 'message bot notification-in-chat';
        el.textContent = '🔔 ' + text;
        if (_messagesEl) {
            _messagesEl.appendChild(el);
            _scrollToBottom();
        }
    }

    function sendQuickAction(text) {
        if (_isStreaming || !_messagesEl) return;
        _lastUserMessage = text;
        _hideActions();
        _addUserBubble(text);
        _showTyping();
        _isStreaming = true;
        _currentBotText = '';
        _currentBotBubble = null;
        _updateSendButton();
        NexusAPI.sendMessage(text);
    }

    function clearChat() {
        if (_messagesEl) {
            _messagesEl.innerHTML = '';
        }
        _currentBotBubble = null;
        _currentBotText = '';
        _currentToolStatus = null;
        _planEl = null;
        _parallelPlanEl = null;
        _isStreaming = false;
        _hideActions();
        _clearImagePreview();
        if (_sendBtn) _sendBtn.disabled = false;
    }

    return { render, onChunk, onTool, onDone, onError, onNotification, onPlan, onPlanStep, onPlanComplete, onParallelPlan, onSubagentEvent, onParallelPlanComplete, sendMessage, sendQuickAction, clearChat };
})();
