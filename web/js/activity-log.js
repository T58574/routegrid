window.NexusActivityLog = (function() {
    var _panelEl = null;
    var _entriesEl = null;
    var _alertBarEl = null;
    var _toggleBtn = null;
    var _isOpen = false;
    var MAX_ENTRIES = 200;

    function render(chatPageEl) {
        // Health alert bar (top of chat-page)
        _alertBarEl = document.createElement('div');
        _alertBarEl.className = 'health-alert-bar';
        _alertBarEl.innerHTML =
            '<span class="health-alert-icon">' +
                '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">' +
                '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>' +
                '<line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>' +
                '</svg>' +
            '</span>' +
            '<div class="health-alert-content"></div>' +
            '<button class="health-alert-dismiss">&times;</button>';
        _alertBarEl.querySelector('.health-alert-dismiss').addEventListener('click', hideHealthAlert);
        chatPageEl.insertBefore(_alertBarEl, chatPageEl.firstChild);

        // Toggle button (appended to chat-wrapper)
        var chatWrapper = chatPageEl.querySelector('.chat-wrapper');
        if (chatWrapper) {
            _toggleBtn = document.createElement('button');
            _toggleBtn.className = 'activity-log-toggle';
            _toggleBtn.innerHTML = '&#9654;';
            _toggleBtn.title = 'System Log';
            _toggleBtn.addEventListener('click', toggle);
            chatWrapper.appendChild(_toggleBtn);
        }

        // Panel
        _panelEl = document.createElement('div');
        _panelEl.className = 'activity-log-panel';

        var header = document.createElement('div');
        header.className = 'activity-log-header';
        header.innerHTML =
            '<div class="activity-log-title">' +
                '<span class="activity-log-dot"></span>' +
                '<span>SYSTEM LOG</span>' +
            '</div>';
        var closeBtn = document.createElement('button');
        closeBtn.className = 'activity-log-close';
        closeBtn.innerHTML = '&times;';
        closeBtn.addEventListener('click', toggle);
        header.appendChild(closeBtn);

        _entriesEl = document.createElement('div');
        _entriesEl.className = 'activity-log-entries';

        _panelEl.appendChild(header);
        _panelEl.appendChild(_entriesEl);
        chatPageEl.appendChild(_panelEl);
    }

    function toggle() {
        _isOpen = !_isOpen;
        var chatPage = document.querySelector('.chat-page');
        if (chatPage) chatPage.classList.toggle('log-open', _isOpen);
        if (_toggleBtn) {
            _toggleBtn.innerHTML = _isOpen ? '&#9664;' : '&#9654;';
        }
    }

    function _formatTs(isoStr) {
        if (!isoStr) return '';
        try {
            var d = new Date(isoStr);
            var h = String(d.getHours()).padStart(2, '0');
            var m = String(d.getMinutes()).padStart(2, '0');
            var s = String(d.getSeconds()).padStart(2, '0');
            var ms = String(d.getMilliseconds()).padStart(3, '0');
            return h + ':' + m + ':' + s + '.' + ms;
        } catch(e) { return ''; }
    }

    function _eventToEntry(data) {
        var ev = data.event;
        var cls = 'log-entry';
        var text = '';

        if (ev === 'provider_select') {
            cls += ' provider';
            text = '\u25b8 ' + (data.provider || '?') + ' \u2192 ' + (data.model || '?');
        } else if (ev === 'tool_start') {
            cls += ' tool';
            var summary = data.args_summary ? ' \u2014 ' + data.args_summary : '';
            text = '\u25b8 ' + (data.tool || '?') + summary;
        } else if (ev === 'tool_end') {
            cls += ' tool';
            var ok = data.success ? '\u2713' : '\u2717';
            text = ok + ' ' + (data.tool || '?') + ' ' + (data.duration_ms || 0) + 'ms';
        } else if (ev === 'plan') {
            cls += ' plan';
            text = '\u25b8 PLAN ' + (data.steps || 0) + ' steps';
        } else if (ev === 'tokens') {
            cls += ' tokens';
            text = '\u2298 IN:' + (data.input || 0) + ' OUT:' + (data.output || 0) + ' (' + (data.provider || '') + ')';
        } else if (ev === 'error') {
            cls += ' error';
            text = '\u2717 ' + (data.provider || '') + ': ' + (data.error || 'unknown');
        } else {
            text = JSON.stringify(data);
        }

        return { cls: cls, text: text, ts: data.ts };
    }

    function addEntry(data) {
        if (!_entriesEl) return;

        var info = _eventToEntry(data);
        var el = document.createElement('div');
        el.className = info.cls;

        var tsSpan = document.createElement('span');
        tsSpan.className = 'log-ts';
        tsSpan.textContent = _formatTs(info.ts);

        var textSpan = document.createElement('span');
        textSpan.className = 'log-text';
        textSpan.textContent = info.text;

        el.appendChild(tsSpan);
        el.appendChild(textSpan);
        _entriesEl.appendChild(el);

        // Auto-scroll
        _entriesEl.scrollTop = _entriesEl.scrollHeight;

        // Prune old entries
        while (_entriesEl.children.length > MAX_ENTRIES) {
            _entriesEl.removeChild(_entriesEl.firstChild);
        }
    }

    function showHealthAlert(data) {
        if (!_alertBarEl) return;
        var providers = data.providers || data;
        var failures = [];
        for (var name in providers) {
            if (!providers[name].ok) {
                failures.push('\u2717 ' + name + ' \u2014 ' + (providers[name].error || 'unavailable'));
            }
        }
        if (failures.length === 0) {
            hideHealthAlert();
            return;
        }
        var contentEl = _alertBarEl.querySelector('.health-alert-content');
        contentEl.innerHTML = '';
        var title = document.createElement('div');
        title.style.fontWeight = '600';
        title.style.marginBottom = '3px';
        title.textContent = '\u26a0 \u041f\u0440\u043e\u0431\u043b\u0435\u043c\u044b \u0441 \u043f\u0440\u043e\u0432\u0430\u0439\u0434\u0435\u0440\u0430\u043c\u0438:';
        contentEl.appendChild(title);
        for (var i = 0; i < failures.length; i++) {
            var line = document.createElement('div');
            line.textContent = failures[i];
            contentEl.appendChild(line);
        }
        _alertBarEl.classList.add('visible');
    }

    function hideHealthAlert() {
        if (_alertBarEl) _alertBarEl.classList.remove('visible');
    }

    function clear() {
        if (_entriesEl) _entriesEl.innerHTML = '';
    }

    return {
        render: render,
        toggle: toggle,
        addEntry: addEntry,
        showHealthAlert: showHealthAlert,
        hideHealthAlert: hideHealthAlert,
        clear: clear,
    };
})();
