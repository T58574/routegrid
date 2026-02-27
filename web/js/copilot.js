window.NexusCopilot = (function() {

    var _activeTextarea = null;
    var _ghostText = '';
    var _cursorPos = 0;
    var _abortController = null;
    var _popupEl = null;
    var _copilotDebounce = null;

    function attach(textarea, contextType) {
        // Wrap textarea in a positioned container
        var container = document.createElement('div');
        container.className = 'copilot-container';
        textarea.parentNode.insertBefore(container, textarea);
        container.appendChild(textarea);

        // Ghost overlay — matches textarea font metrics exactly
        var ghost = document.createElement('div');
        ghost.className = 'copilot-ghost-overlay';
        container.appendChild(ghost);

        // Copy textarea styles to ghost overlay
        _syncStyles(textarea, ghost);

        // Floating button
        var btn = document.createElement('button');
        btn.className = 'copilot-btn';
        btn.innerHTML = '✨ Нексус';
        btn.type = 'button';
        btn.tabIndex = -1;
        container.appendChild(btn);

        // Scroll sync
        textarea.addEventListener('scroll', function() {
            ghost.scrollTop = textarea.scrollTop;
        });

        // Show button on focus
        textarea.addEventListener('focus', function() {
            btn.classList.add('visible');
        });
        textarea.addEventListener('blur', function(e) {
            if (e.relatedTarget === btn) return;
            setTimeout(function() {
                if (!_popupEl || !_popupEl.contains(document.activeElement)) {
                    btn.classList.remove('visible');
                }
            }, 200);
        });

        // Button events
        btn.addEventListener('mousedown', function(e) { e.preventDefault(); });
        btn.addEventListener('click', function(e) {
            e.preventDefault();
            _showPopup(textarea, contextType, container);
        });

        // Hotkeys
        textarea.addEventListener('keydown', function(e) {
            // Tab — accept ghost text
            if (e.key === 'Tab' && _ghostText && _activeTextarea === textarea) {
                e.preventDefault();
                _acceptGhost(textarea);
                return;
            }
            // Escape — dismiss ghost text
            if (e.key === 'Escape' && _ghostText && _activeTextarea === textarea) {
                e.preventDefault();
                _dismissGhost();
                return;
            }
            // Ctrl+K — popup
            if (e.key === 'k' && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                _showPopup(textarea, contextType, container);
                return;
            }
            // Ctrl+Space — auto-complete (debounced)
            if (e.key === ' ' && e.ctrlKey) {
                e.preventDefault();
                clearTimeout(_copilotDebounce);
                _copilotDebounce = setTimeout(function() {
                    _runCopilot(textarea, contextType, '');
                }, 300);
                return;
            }
            // Any typing dismisses ghost
            if (_ghostText && _activeTextarea === textarea && !e.ctrlKey && !e.metaKey && !e.altKey) {
                var ignore = ['Shift', 'Control', 'Alt', 'Meta', 'CapsLock'];
                if (ignore.indexOf(e.key) === -1) {
                    _dismissGhost();
                }
            }
        });

        textarea._copilot = { container: container, ghost: ghost, btn: btn, contextType: contextType };
    }

    function _syncStyles(textarea, ghost) {
        var cs = getComputedStyle(textarea);
        ghost.style.padding = cs.padding;
        ghost.style.fontSize = cs.fontSize;
        ghost.style.fontFamily = cs.fontFamily;
        ghost.style.lineHeight = cs.lineHeight;
        ghost.style.letterSpacing = cs.letterSpacing;
        ghost.style.wordSpacing = cs.wordSpacing;
        ghost.style.textIndent = cs.textIndent;
        ghost.style.borderWidth = cs.borderWidth;
        ghost.style.borderStyle = 'solid';
        ghost.style.borderColor = 'transparent';
    }

    function _showPopup(textarea, contextType, container) {
        _closePopup();

        var popup = document.createElement('div');
        popup.className = 'copilot-popup';

        var actions = [
            { label: 'Дописать', icon: '✏️', instruction: '' },
            { label: 'Улучшить', icon: '✨', instruction: 'improve' },
            { label: 'Сократить', icon: '📝', instruction: 'shorter' },
            { label: 'Развернуть', icon: '📖', instruction: 'expand' },
        ];

        if (contextType === 'prompt') {
            actions.push(
                { label: 'Сделать чётче', icon: '🎯', instruction: 'clearer' },
                { label: 'Добавить примеры', icon: '📋', instruction: 'add_examples' },
                { label: 'Под JSON output', icon: '{ }', instruction: 'json_output' }
            );
        }

        actions.forEach(function(action) {
            var item = document.createElement('button');
            item.className = 'copilot-popup-item';
            item.type = 'button';
            item.innerHTML = '<span class="copilot-popup-icon">' + action.icon + '</span>' + action.label;
            item.addEventListener('click', function() {
                _closePopup();
                _runCopilot(textarea, contextType, action.instruction);
            });
            popup.appendChild(item);
        });

        // Custom instruction
        var customRow = document.createElement('div');
        customRow.className = 'copilot-popup-custom';
        var customInput = document.createElement('input');
        customInput.className = 'copilot-popup-input';
        customInput.placeholder = 'Своя инструкция...';
        customInput.addEventListener('keydown', function(e) {
            e.stopPropagation();
            if (e.key === 'Enter' && customInput.value.trim()) {
                _closePopup();
                _runCopilot(textarea, contextType, customInput.value.trim());
            }
            if (e.key === 'Escape') {
                _closePopup();
                textarea.focus();
            }
        });
        customRow.appendChild(customInput);
        popup.appendChild(customRow);

        container.appendChild(popup);
        _popupEl = popup;
        setTimeout(function() { customInput.focus(); }, 30);
    }

    function _closePopup() {
        if (_popupEl) {
            _popupEl.remove();
            _popupEl = null;
        }
    }

    function _runCopilot(textarea, contextType, instruction) {
        _dismissGhost();
        _activeTextarea = textarea;
        _cursorPos = textarea.selectionStart;
        _ghostText = '';

        if (_abortController) _abortController.abort();
        _abortController = new AbortController();

        var copilot = textarea._copilot;
        var ghost = copilot.ghost;
        var isReplacement = ['improve', 'shorter', 'expand', 'clearer', 'add_examples', 'json_output'].indexOf(instruction) !== -1;

        // Re-sync styles (in case textarea was hidden during attach)
        _syncStyles(textarea, ghost);

        // Show loading cursor
        ghost.innerHTML = '';
        if (!isReplacement) {
            var hiddenSpan = document.createElement('span');
            hiddenSpan.className = 'copilot-ghost-hidden';
            hiddenSpan.textContent = textarea.value.substring(0, _cursorPos);
            ghost.appendChild(hiddenSpan);
        }
        var cursor = document.createElement('span');
        cursor.className = 'copilot-ghost-cursor';
        ghost.appendChild(cursor);
        ghost.classList.add('active');
        ghost.scrollTop = textarea.scrollTop;

        copilot._isReplacement = isReplacement;

        // Fetch SSE stream
        var headers = { 'Content-Type': 'application/json' };
        var token = NexusAPI.getToken();
        if (token) headers['Authorization'] = 'Bearer ' + token;

        fetch('/api/copilot', {
            method: 'POST',
            headers: headers,
            body: JSON.stringify({
                context_type: contextType,
                full_text: textarea.value,
                cursor_position: _cursorPos,
                instruction: instruction
            }),
            signal: _abortController.signal
        }).then(function(response) {
            if (!response.ok) throw new Error('HTTP ' + response.status);
            var reader = response.body.getReader();
            var decoder = new TextDecoder();
            var buffer = '';

            function read() {
                reader.read().then(function(result) {
                    if (result.done) {
                        _finishGhost(textarea);
                        return;
                    }
                    buffer += decoder.decode(result.value, { stream: true });
                    var lines = buffer.split('\n');
                    buffer = lines.pop();

                    lines.forEach(function(line) {
                        if (!line.startsWith('data: ')) return;
                        var data = line.substring(6);
                        if (data === '[DONE]') return;
                        try {
                            var parsed = JSON.parse(data);
                            if (parsed.text) {
                                _ghostText += parsed.text;
                                _updateGhostDisplay(textarea);
                            }
                        } catch(e) {}
                    });
                    read();
                }).catch(function(err) {
                    if (err.name !== 'AbortError') console.error('Copilot stream error:', err);
                    ghost.classList.remove('active');
                });
            }
            read();
        }).catch(function(err) {
            if (err.name !== 'AbortError') console.error('Copilot fetch error:', err);
            ghost.classList.remove('active');
        });
    }

    function _updateGhostDisplay(textarea) {
        var copilot = textarea._copilot;
        var ghost = copilot.ghost;
        var isReplacement = copilot._isReplacement;

        ghost.innerHTML = '';

        if (isReplacement) {
            var ghostSpan = document.createElement('span');
            ghostSpan.className = 'copilot-ghost-text';
            ghostSpan.textContent = _ghostText;
            ghost.appendChild(ghostSpan);
        } else {
            var hidden = document.createElement('span');
            hidden.className = 'copilot-ghost-hidden';
            hidden.textContent = textarea.value.substring(0, _cursorPos);
            var ghostSpan = document.createElement('span');
            ghostSpan.className = 'copilot-ghost-text';
            ghostSpan.textContent = _ghostText;
            ghost.appendChild(hidden);
            ghost.appendChild(ghostSpan);
        }

        var cursor = document.createElement('span');
        cursor.className = 'copilot-ghost-cursor';
        ghost.appendChild(cursor);
        ghost.scrollTop = textarea.scrollTop;
    }

    function _finishGhost(textarea) {
        var copilot = textarea._copilot;

        if (!_ghostText) {
            copilot.ghost.classList.remove('active');
            return;
        }

        // Remove blinking cursor
        var cursors = copilot.ghost.querySelectorAll('.copilot-ghost-cursor');
        cursors.forEach(function(c) { c.remove(); });

        // Show hint
        var hint = document.createElement('div');
        hint.className = 'copilot-hint';
        hint.innerHTML = '<span class="copilot-hint-key">Tab</span> принять <span class="copilot-hint-key">Esc</span> отклонить';
        copilot.container.appendChild(hint);

        textarea.focus();
    }

    function _acceptGhost(textarea) {
        var copilot = textarea._copilot;
        var isReplacement = copilot._isReplacement;

        if (isReplacement) {
            textarea.value = _ghostText;
            textarea.selectionStart = textarea.selectionEnd = _ghostText.length;
        } else {
            var before = textarea.value.substring(0, _cursorPos);
            var after = textarea.value.substring(_cursorPos);
            textarea.value = before + _ghostText + after;
            textarea.selectionStart = textarea.selectionEnd = _cursorPos + _ghostText.length;
        }

        textarea.dispatchEvent(new Event('input', { bubbles: true }));
        _cleanupGhost(copilot);
    }

    function _dismissGhost() {
        if (!_activeTextarea) return;
        var ta = _activeTextarea;
        var copilot = ta._copilot;
        if (copilot) _cleanupGhost(copilot);
        ta.focus();
    }

    function _cleanupGhost(copilot) {
        if (_abortController) { _abortController.abort(); _abortController = null; }
        _ghostText = '';
        _activeTextarea = null;
        copilot.ghost.innerHTML = '';
        copilot.ghost.classList.remove('active');
        var hint = copilot.container.querySelector('.copilot-hint');
        if (hint) hint.remove();
    }

    function run(textarea, instruction) {
        if (!textarea || !textarea._copilot) return;
        _runCopilot(textarea, textarea._copilot.contextType, instruction);
    }

    // ── Proactive features ────────────────────────────────────────────────────

    var _suggestionEl = null;
    var _quickActionsEl = null;
    var _proactiveRefreshTimer = null;

    function initProactive(sendMessageFn) {
        _createSuggestionCard(sendMessageFn);
        _createQuickActionsBar(sendMessageFn);
        _loadProactive(sendMessageFn);

        // Refresh every 30 min
        _proactiveRefreshTimer = setInterval(function() {
            _loadProactive(sendMessageFn);
        }, 30 * 60 * 1000);

        // Refresh on page focus
        document.addEventListener('visibilitychange', function() {
            if (!document.hidden) _loadProactive(sendMessageFn);
        });
    }

    function _createSuggestionCard(sendMessageFn) {
        _suggestionEl = document.createElement('div');
        _suggestionEl.className = 'copilot-suggestion-card';
        _suggestionEl.style.display = 'none';
        document.body.appendChild(_suggestionEl);
    }

    function _createQuickActionsBar(sendMessageFn) {
        _quickActionsEl = document.createElement('div');
        _quickActionsEl.className = 'copilot-quick-actions';
        // Insertion is deferred until chat renders; _mountQuickActions() does it
    }

    function _mountQuickActions() {
        if (!_quickActionsEl || _quickActionsEl.parentNode) return;
        var chatInput = document.querySelector('.input-area');
        if (!chatInput || !chatInput.parentNode) return;
        chatInput.parentNode.insertBefore(_quickActionsEl, chatInput);
    }

    function _loadProactive(sendMessageFn) {
        var headers = {};
        if (typeof NexusAPI !== 'undefined') {
            var token = NexusAPI.getToken();
            if (token) headers['Authorization'] = 'Bearer ' + token;
        }

        fetch('/api/copilot/suggestions', { headers: headers })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(data) {
                if (!data || !data.suggestions || !data.suggestions.length) {
                    if (_suggestionEl) _suggestionEl.style.display = 'none';
                    return;
                }
                _showSuggestion(data.suggestions[0], sendMessageFn);
            })
            .catch(function() {});

        fetch('/api/copilot/quick-actions', { headers: headers })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(data) {
                if (!data || !data.actions || !_quickActionsEl) return;
                _mountQuickActions();
                _renderQuickActions(data.actions, sendMessageFn);
            })
            .catch(function() {});
    }

    function _showSuggestion(suggestion, sendMessageFn) {
        if (!_suggestionEl) return;

        _suggestionEl.innerHTML = '';

        var text = document.createElement('span');
        text.className = 'copilot-suggestion-text';
        text.textContent = suggestion.text;

        var actBtn = document.createElement('button');
        actBtn.className = 'copilot-suggestion-act';
        actBtn.textContent = 'Выполнить';
        actBtn.addEventListener('click', function() {
            _suggestionEl.style.display = 'none';
            if (sendMessageFn && suggestion.action_payload) sendMessageFn(suggestion.action_payload);
        });

        var closeBtn = document.createElement('button');
        closeBtn.className = 'copilot-suggestion-close';
        closeBtn.textContent = '×';
        closeBtn.setAttribute('aria-label', 'Закрыть');
        closeBtn.addEventListener('click', function() {
            _suggestionEl.style.display = 'none';
        });

        _suggestionEl.appendChild(text);
        _suggestionEl.appendChild(actBtn);
        _suggestionEl.appendChild(closeBtn);
        _suggestionEl.style.display = 'flex';
    }

    function _renderQuickActions(actions, sendMessageFn) {
        if (!_quickActionsEl) return;
        _quickActionsEl.innerHTML = '';

        actions.forEach(function(action) {
            var pill = document.createElement('button');
            pill.className = 'copilot-quick-pill';
            pill.textContent = (action.icon ? action.icon + ' ' : '') + action.label;
            pill.title = action.message;
            pill.addEventListener('click', function() {
                if (sendMessageFn) sendMessageFn(action.message);
            });
            _quickActionsEl.appendChild(pill);
        });
    }

    return { attach: attach, run: run, initProactive: initProactive };
})();
