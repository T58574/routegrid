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
    let _lastUserMessage = '';
    let _actionsEl = null;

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

    function _startRecording() {
        navigator.mediaDevices.getUserMedia({ audio: true }).then(function(stream) {
            _audioChunks = [];
            var mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
            _mediaRecorder = new MediaRecorder(stream, { mimeType: mimeType });

            _mediaRecorder.addEventListener('dataavailable', function(e) {
                if (e.data.size > 0) _audioChunks.push(e.data);
            });

            _mediaRecorder.addEventListener('stop', function() {
                stream.getTracks().forEach(function(t) { t.stop(); });
                if (_audioChunks.length === 0) return;
                var blob = new Blob(_audioChunks, { type: mimeType });
                _sendVoice(blob);
            });

            _mediaRecorder.start();
            _isRecording = true;
            _micBtn.classList.add('recording');
        }).catch(function(err) {
            console.error('Mic access denied:', err);
        });
    }

    function _stopRecording() {
        if (_mediaRecorder && _mediaRecorder.state !== 'inactive') {
            _mediaRecorder.stop();
        }
        _isRecording = false;
        _micBtn.classList.remove('recording');
    }

    function _sendVoice(blob) {
        _micBtn.classList.add('transcribing');
        var formData = new FormData();
        formData.append('file', blob, 'voice.webm');

        var headers = {};
        var token = NexusAPI.getToken();
        if (token) headers['Authorization'] = 'Bearer ' + token;

        fetch('/api/voice', { method: 'POST', body: formData, headers: headers })
            .then(function(resp) {
                if (!resp.ok) throw new Error('STT failed');
                return resp.json();
            })
            .then(function(data) {
                _micBtn.classList.remove('transcribing');
                if (data.text) {
                    _inputEl.value = data.text;
                    _autoResize();
                    _inputEl.focus();
                }
            })
            .catch(function(err) {
                _micBtn.classList.remove('transcribing');
                console.error('Voice transcription error:', err);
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
    function _addTtsButton(bubble, text) {
        var btn = document.createElement('button');
        btn.className = 'tts-btn';
        btn.title = 'Озвучить';
        btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>';
        btn.addEventListener('click', function() { _playTts(text, btn); });
        bubble.appendChild(btn);
    }

    function _playTts(text, btn) {
        btn.disabled = true;
        btn.classList.add('loading');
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
                btn.disabled = false;
                btn.classList.remove('loading');
                var url = URL.createObjectURL(blob);
                var audio = new Audio(url);
                audio.play();
                audio.addEventListener('ended', function() { URL.revokeObjectURL(url); });
            })
            .catch(function(err) {
                btn.disabled = false;
                btn.classList.remove('loading');
                console.error('TTS error:', err);
            });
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
        _isStreaming = false;
        _hideActions();
        _clearImagePreview();
        if (_sendBtn) _sendBtn.disabled = false;
    }

    return { render, onChunk, onTool, onDone, onError, onNotification, sendMessage, sendQuickAction, clearChat };
})();
