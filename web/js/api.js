window.NexusAPI = (function() {
    let _ws = null;
    let _token = new URLSearchParams(window.location.search).get('token') || sessionStorage.getItem('nexus_token') || '';
    if (_token) {
        sessionStorage.setItem('nexus_token', _token);
        var _cleanUrl = new URL(window.location);
        if (_cleanUrl.searchParams.has('token')) {
            _cleanUrl.searchParams.delete('token');
            window.history.replaceState({}, '', _cleanUrl);
        }
    }
    let _onChunk = null;
    let _onTool = null;
    let _onDone = null;
    let _onError = null;
    let _onNotification = null;
    let _connectionCallbacks = [];
    let _reconnectTimer = null;

    function _authHeaders() {
        const h = { 'Content-Type': 'application/json' };
        if (_token) h['Authorization'] = 'Bearer ' + _token;
        return h;
    }

    function connectChat(onChunk, onTool, onDone, onError) {
        _onChunk = onChunk;
        _onTool = onTool;
        _onDone = onDone;
        _onError = onError;
        _connect();
    }

    function _connect() {
        if (_reconnectTimer) { clearTimeout(_reconnectTimer); _reconnectTimer = null; }
        const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        let url = proto + '//' + location.host + '/ws/chat';
        if (_token) url += '?token=' + encodeURIComponent(_token);
        _ws = new WebSocket(url);
        _ws.onopen = function() {
            _connectionCallbacks.forEach(function(cb) { cb(true); });
        };
        _ws.onmessage = function(e) {
            try {
                const msg = JSON.parse(e.data);
                if (msg.type === 'chunk' && _onChunk) _onChunk(msg.data);
                else if (msg.type === 'tool' && _onTool) _onTool(msg.name);
                else if (msg.type === 'done' && _onDone) _onDone();
                else if (msg.type === 'error' && _onError) _onError(msg.message);
                else if (msg.type === 'notification' && _onNotification) _onNotification(msg.text);
            } catch(err) { console.error('WS parse error:', err); }
        };
        _ws.onclose = function() {
            _connectionCallbacks.forEach(function(cb) { cb(false); });
            _reconnectTimer = setTimeout(_connect, 3000);
        };
        _ws.onerror = function(err) { console.error('WS error:', err); };
    }

    function sendMessage(text) {
        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(JSON.stringify({ type: 'message', content: text }));
        }
    }

    function cancelMessage() {
        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(JSON.stringify({ type: 'cancel' }));
        }
    }

    function isConnected() { return _ws && _ws.readyState === WebSocket.OPEN; }

    function getToken() { return _token; }

    function onConnectionChange(cb) { _connectionCallbacks.push(cb); }

    function onNotification(cb) { _onNotification = cb; }

    async function postForm(endpoint, formData) {
        const headers = {};
        if (_token) headers['Authorization'] = 'Bearer ' + _token;
        const resp = await fetch(endpoint, { method: 'POST', headers: headers, body: formData });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        return resp.json();
    }

    async function get(endpoint) {
        const resp = await fetch(endpoint, { headers: _authHeaders() });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        return resp.json();
    }

    async function post(endpoint, body) {
        const resp = await fetch(endpoint, {
            method: 'POST',
            headers: _authHeaders(),
            body: body ? JSON.stringify(body) : undefined,
        });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        return resp.json();
    }

    async function httpDelete(endpoint) {
        const resp = await fetch(endpoint, {
            method: 'DELETE',
            headers: _authHeaders(),
        });
        if (!resp.ok) throw new Error('HTTP ' + resp.status);
        return resp.json();
    }

    return {
        connectChat, sendMessage, cancelMessage, isConnected, onConnectionChange,
        get, post, postForm, httpDelete, getToken, onNotification,
    };
})();
