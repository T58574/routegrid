/**
 * @module copilot | AI inline completion for textareas with ghost text, popup actions, and proactive suggestions
 * @screen chat, hub
 * @api POST /api/copilot, GET /api/copilot/suggestions
 * @deps nx-utils, nx-api
 */
window.NexusCopilot = (function() {

    var _activeTextarea = null;
    var _ghostText = '';
    var _cursorPos = 0;
    var _abortController = null;
    var _popupEl = null;

    var _triggerCopilot = NX.debounce(function(textarea, contextType) {
        _runCopilot(textarea, contextType, '');
    }, 300);

    function attach(textarea, contextType) {
        var container = NX.el('div', 'copilot-container');
        textarea.parentNode.insertBefore(container, textarea);
        container.appendChild(textarea);

        var ghost = NX.el('div', 'copilot-ghost-overlay');
        container.appendChild(ghost);
        _syncStyles(textarea, ghost);

        var btn = NX.el('button', 'copilot-btn');
        btn.innerHTML = '✨ Нексус';
        btn.type = 'button';
        btn.tabIndex = -1;
        container.appendChild(btn);

        textarea.addEventListener('scroll', function() { ghost.scrollTop = textarea.scrollTop; });
        textarea.addEventListener('focus', function() { btn.classList.add('visible'); });
        textarea.addEventListener('blur', function(e) {
            if (e.relatedTarget === btn) return;
            setTimeout(function() {
                if (!_popupEl || !_popupEl.contains(document.activeElement)) {
                    btn.classList.remove('visible');
                }
            }, 200);
        });

        btn.addEventListener('mousedown', function(e) { e.preventDefault(); });
        btn.addEventListener('click', function(e) {
            e.preventDefault();
            _showPopup(textarea, contextType, container);
        });

        textarea.addEventListener('keydown', function(e) {
            if (e.key === 'Tab' && _ghostText && _activeTextarea === textarea) {
                e.preventDefault();
                _acceptGhost(textarea);
                return;
            }
            if (e.key === 'Escape' && _ghostText && _activeTextarea === textarea) {
                e.preventDefault();
                _dismissGhost();
                return;
            }
            if (e.key === 'k' && (e.ctrlKey || e.metaKey)) {
                e.preventDefault();
                _showPopup(textarea, contextType, container);
                return;
            }
            if (e.key === ' ' && e.ctrlKey) {
                e.preventDefault();
                _triggerCopilot(textarea, contextType);
                return;
            }
            if (_ghostText && _activeTextarea === textarea && !e.ctrlKey && !e.metaKey && !e.altKey) {
                var ignore = ['Shift', 'Control', 'Alt', 'Meta', 'CapsLock'];
                if (ignore.indexOf(e.key) === -1) _dismissGhost();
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

    var REPLACE_INSTRUCTIONS = ['improve', 'shorter', 'expand', 'clearer', 'add_examples', 'json_output'];

    function _showPopup(textarea, contextType, container) {
        _closePopup();

        var popup = NX.el('div', 'copilot-popup');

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
            var item = NX.el('button', 'copilot-popup-item');
            item.type = 'button';
            item.innerHTML = '<span class="copilot-popup-icon">' + action.icon + '</span>' + action.label;
            item.addEventListener('click', function() {
                _closePopup();
                _runCopilot(textarea, contextType, action.instruction);
            });
            popup.appendChild(item);
        });

        var customRow = NX.el('div', 'copilot-popup-custom');
        var customInput = NX.el('input', 'copilot-popup-input');
        customInput.placeholder = 'Своя инструкция...';
        customInput.addEventListener('keydown', function(e) {
            e.stopPropagation();
            if (e.key === 'Enter' && customInput.value.trim()) {
                _closePopup();
                _runCopilot(textarea, contextType, customInput.value.trim());
            }
            if (e.key === 'Escape') { _closePopup(); textarea.focus(); }
        });
        customRow.appendChild(customInput);
        popup.appendChild(customRow);

        container.appendChild(popup);
        _popupEl = popup;
        setTimeout(function() { customInput.focus(); }, 30);
    }

    function _closePopup() {
        if (_popupEl) { _popupEl.remove(); _popupEl = null; }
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
        var isReplacement = REPLACE_INSTRUCTIONS.indexOf(instruction) !== -1;

        _syncStyles(textarea, ghost);

        ghost.innerHTML = '';
        if (!isReplacement) {
            var hiddenSpan = NX.el('span', 'copilot-ghost-hidden');
            hiddenSpan.textContent = textarea.value.substring(0, _cursorPos);
            ghost.appendChild(hiddenSpan);
        }
        ghost.appendChild(NX.el('span', 'copilot-ghost-cursor'));
        ghost.classList.add('active');
        ghost.scrollTop = textarea.scrollTop;

        copilot._isReplacement = isReplacement;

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
                    if (result.done) { _finishGhost(textarea); return; }
                    buffer += decoder.decode(result.value, { stream: true });
                    var lines = buffer.split('\n');
                    buffer = lines.pop();
                    lines.forEach(function(line) {
                        if (!line.startsWith('data: ')) return;
                        var data = line.substring(6);
                        if (data === '[DONE]') return;
                        try {
                            var parsed = JSON.parse(data);
                            if (parsed.text) { _ghostText += parsed.text; _updateGhostDisplay(textarea); }
                        } catch (e) {}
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
        ghost.innerHTML = '';
        if (!copilot._isReplacement) {
            var hidden = NX.el('span', 'copilot-ghost-hidden');
            hidden.textContent = textarea.value.substring(0, _cursorPos);
            ghost.appendChild(hidden);
        }
        var ghostSpan = NX.el('span', 'copilot-ghost-text');
        ghostSpan.textContent = _ghostText;
        ghost.appendChild(ghostSpan);
        ghost.appendChild(NX.el('span', 'copilot-ghost-cursor'));
        ghost.scrollTop = textarea.scrollTop;
    }

    function _finishGhost(textarea) {
        var copilot = textarea._copilot;
        if (!_ghostText) { copilot.ghost.classList.remove('active'); return; }
        copilot.ghost.querySelectorAll('.copilot-ghost-cursor').forEach(function(c) { c.remove(); });
        var hint = NX.el('div', 'copilot-hint');
        hint.innerHTML = '<span class="copilot-hint-key">Tab</span> принять <span class="copilot-hint-key">Esc</span> отклонить';
        copilot.container.appendChild(hint);
        textarea.focus();
    }

    function _acceptGhost(textarea) {
        var copilot = textarea._copilot;
        if (copilot._isReplacement) {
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
        if (ta._copilot) _cleanupGhost(ta._copilot);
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

    function initProactive(sendMessageFn) {
        _suggestionEl = NX.el('div', 'copilot-suggestion-card');
        _suggestionEl.style.display = 'none';
        document.body.appendChild(_suggestionEl);

        _loadProactive(sendMessageFn);
        setInterval(function() { _loadProactive(sendMessageFn); }, 30 * 60 * 1000);
        document.addEventListener('visibilitychange', function() {
            if (!document.hidden) _loadProactive(sendMessageFn);
        });
    }

    function _loadProactive(sendMessageFn) {
        var headers = {};
        var token = NexusAPI.getToken();
        if (token) headers['Authorization'] = 'Bearer ' + token;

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
    }

    function _showSuggestion(suggestion, sendMessageFn) {
        if (!_suggestionEl) return;
        _suggestionEl.innerHTML = '';

        var text = NX.el('span', 'copilot-suggestion-text');
        text.textContent = suggestion.text;

        var actBtn = NX.el('button', 'copilot-suggestion-act');
        actBtn.textContent = 'Выполнить';
        actBtn.addEventListener('click', function() {
            _suggestionEl.style.display = 'none';
            if (sendMessageFn && suggestion.action_payload) sendMessageFn(suggestion.action_payload);
        });

        var closeBtn = NX.el('button', 'copilot-suggestion-close');
        closeBtn.textContent = '×';
        closeBtn.setAttribute('aria-label', 'Закрыть');
        closeBtn.addEventListener('click', function() { _suggestionEl.style.display = 'none'; });

        _suggestionEl.appendChild(text);
        _suggestionEl.appendChild(actBtn);
        _suggestionEl.appendChild(closeBtn);
        _suggestionEl.style.display = 'flex';
    }

    return { attach: attach, run: run, initProactive: initProactive };
})();
