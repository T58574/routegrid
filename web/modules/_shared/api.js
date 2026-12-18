/**
 * @module nx-api | Centralized API client with WebSocket + HTTP methods
 * @deps none
 */
window.NexusAPI = (function() {
    var _ws = null;
    var _token = new URLSearchParams(location.search).get('token') ||
        localStorage.getItem('nexus_token') || sessionStorage.getItem('nexus_token') || '';
    if (_token) {
        localStorage.setItem('nexus_token', _token);
        sessionStorage.setItem('nexus_token', _token);
        var u = new URL(location);
        if (u.searchParams.has('token')) {
            u.searchParams.delete('token');
            history.replaceState({}, '', u);
        }
    }

    var _handlers = {};
    var _connectionCallbacks = [];
    var _reconnectTimer = null;
    var _reconnectAttempt = 0;
    var _heartbeatTimer = null;
    var _pendingMessages = [];  // queued during disconnect

    function _authHeaders() {
        var h = { 'Content-Type': 'application/json' };
        if (_token) h['Authorization'] = 'Bearer ' + _token;
        return h;
    }

    async function _httpError(resp) {
        var fallback = 'HTTP ' + resp.status;
        var detail = fallback;
        try {
            var data = await resp.json();
            detail = (data.detail || data.error || data.message || '').trim() || fallback;
        } catch(_) {
            try { var t = await resp.text(); if (t.trim()) detail = t.trim(); } catch(_) {}
        }
        var err = new Error(detail);
        err.status = resp.status;
        return err;
    }

    // Unified HTTP method
    async function _request(method, endpoint, body) {
        var opts = { method: method, headers: _authHeaders() };
        if (body !== undefined) opts.body = JSON.stringify(body);
        var resp = await fetch(endpoint, opts);
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    function connectChat(opts) {
        _handlers = opts;
        _connect();
    }

    function _connect() {
        if (_reconnectTimer) { clearTimeout(_reconnectTimer); _reconnectTimer = null; }
        var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        var url = proto + '//' + location.host + '/ws/chat';
        if (_token) url += '?token=' + encodeURIComponent(_token);
        _ws = new WebSocket(url);
        _ws.onopen = function() {
            _reconnectAttempt = 0;
            _connectionCallbacks.forEach(function(cb) { cb(true); });
            // Start heartbeat
            _startHeartbeat();
            // Flush queued messages
            while (_pendingMessages.length > 0) {
                var msg = _pendingMessages.shift();
                try { _ws.send(msg); } catch(e) { _pendingMessages.unshift(msg); break; }
            }
        };
        _ws.onmessage = function(e) {
            try {
                var msg = JSON.parse(e.data);
                // Map message types to handler names: 'chunk' -> 'onChunk', 'plan_step' -> 'onPlanStep'
                var handlerName = 'on' + msg.type.replace(/(^|_)([a-z])/g, function(_, __, c) { return c.toUpperCase(); });
                var fn = _handlers[handlerName];
                if (fn) {
                    // Special cases with different arg shapes
                    if (msg.type === 'chunk') fn(msg.data);
                    else if (msg.type === 'tool') fn(msg.name);
                    else if (msg.type === 'claude_tool') fn(msg.name);
                    else if (msg.type === 'error') fn(msg.message);
                    else if (msg.type === 'notification') fn(msg.text);
                    else if (msg.type === 'dashboard_update') fn(msg.section, msg.data);
                    else fn(msg.data || msg);
                }
            } catch(err) { console.error('WS parse error:', err); }
        };
        _ws.onclose = function() {
            _stopHeartbeat();
            _connectionCallbacks.forEach(function(cb) { cb(false); });
            _reconnectAttempt++;
            var delay = Math.min(1000 * Math.pow(2, _reconnectAttempt - 1), 30000);
            _reconnectTimer = setTimeout(_connect, delay);
        };
        _ws.onerror = function() {};
    }

    function _startHeartbeat() {
        _stopHeartbeat();
        _heartbeatTimer = setInterval(function() {
            if (_ws && _ws.readyState === WebSocket.OPEN) {
                try { _ws.send(JSON.stringify({ type: 'ping' })); }
                catch(e) { /* connection lost, onclose will fire */ }
            }
        }, 30000);
    }

    function _stopHeartbeat() {
        if (_heartbeatTimer) { clearInterval(_heartbeatTimer); _heartbeatTimer = null; }
    }

    function sendMessage(text, sessionId) {
        var payloadObj = { type: 'message', content: text, session_id: sessionId || null };
        var payload = JSON.stringify(payloadObj);
        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(payload);
        } else {
            // Queue for delivery on reconnect
            _pendingMessages.push(payload);
        }
    }

    function cancelMessage() {
        if (_ws && _ws.readyState === WebSocket.OPEN)
            _ws.send(JSON.stringify({ type: 'cancel' }));
    }

    function isConnected() { return _ws && _ws.readyState === WebSocket.OPEN; }
    function getToken() { return _token; }
    function onConnectionChange(cb) { _connectionCallbacks.push(cb); }

    // Convenience setters for late-bound handlers
    function onNotification(cb) { _handlers.onNotification = cb; }
    function onBudgetAlert(cb) { _handlers.onBudgetAlert = cb; }
    function onDashboardUpdate(cb) { _handlers.onDashboardUpdate = cb; }

    async function postForm(endpoint, formData) {
        var headers = {};
        if (_token) headers['Authorization'] = 'Bearer ' + _token;
        var resp = await fetch(endpoint, { method: 'POST', headers: headers, body: formData });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    return {
        connectChat: connectChat,
        sendMessage: sendMessage,
        cancelMessage: cancelMessage,
        isConnected: isConnected,
        getToken: getToken,
        onConnectionChange: onConnectionChange,
        onNotification: onNotification,
        onBudgetAlert: onBudgetAlert,
        onDashboardUpdate: onDashboardUpdate,
        postForm: postForm,
        get:    function(ep)    { return _request('GET', ep); },
        post:   function(ep, b) { return _request('POST', ep, b); },
        put:    function(ep, b) { return _request('PUT', ep, b); },
        patch:  function(ep, b) { return _request('PATCH', ep, b); },
        delete: function(ep)    { return _request('DELETE', ep); },
        httpDelete: function(ep) { return _request('DELETE', ep); },
    };
})();
