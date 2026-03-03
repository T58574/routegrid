window.NexusAPI = (function() {
    let _ws = null;
    let _token = new URLSearchParams(window.location.search).get('token') ||
        localStorage.getItem('nexus_token') ||
        sessionStorage.getItem('nexus_token') ||
        '';
    if (_token) {
        localStorage.setItem('nexus_token', _token);
        sessionStorage.setItem('nexus_token', _token);
        var _cleanUrl = new URL(window.location);
        if (_cleanUrl.searchParams.has('token')) {
            _cleanUrl.searchParams.delete('token');
            window.history.replaceState({}, '', _cleanUrl);
        }
    }
    let _onChunk = null;
    let _onTool = null;
    let _onClaudeTool = null;
    let _onDone = null;
    let _onError = null;
    let _onNotification = null;
    let _onPlan = null;
    let _onPlanStep = null;
    let _onPlanComplete = null;
    let _onParallelPlan = null;
    let _onParallelPlanComplete = null;
    let _onSubagentEvent = null;
    let _onToolDone = null;
    let _onToolResult = null;
    let _onSessionNamed = null;
    let _onBudgetAlert = null;
    let _onDashboardUpdate = null;
    let _onActivityLog = null;
    let _onHealthAlert = null;
    let _connectionCallbacks = [];
    let _reconnectTimer = null;
    let _reconnectAttempt = 0;

    function _authHeaders() {
        const h = { 'Content-Type': 'application/json' };
        if (_token) h['Authorization'] = 'Bearer ' + _token;
        return h;
    }

    async function _httpError(resp) {
        var fallback = 'HTTP ' + resp.status;
        var detail = fallback;
        try {
            var data = await resp.json();
            if (data && typeof data.detail === 'string' && data.detail.trim()) detail = data.detail.trim();
            else if (data && typeof data.error === 'string' && data.error.trim()) detail = data.error.trim();
            else if (data && typeof data.message === 'string' && data.message.trim()) detail = data.message.trim();
        } catch(_) {
            try {
                var text = await resp.text();
                if (text && text.trim()) detail = text.trim();
            } catch(_) {}
        }
        var err = new Error(detail || fallback);
        err.status = resp.status;
        return err;
    }

    function connectChat(opts) {
        _onChunk = opts.onChunk || null;
        _onTool = opts.onTool || null;
        _onClaudeTool = opts.onClaudeTool || null;
        _onDone = opts.onDone || null;
        _onError = opts.onError || null;
        _onPlan = opts.onPlan || null;
        _onPlanStep = opts.onPlanStep || null;
        _onPlanComplete = opts.onPlanComplete || null;
        _onParallelPlan = opts.onParallelPlan || null;
        _onParallelPlanComplete = opts.onParallelPlanComplete || null;
        _onSubagentEvent = opts.onSubagentEvent || null;
        _onToolDone = opts.onToolDone || null;
        _onToolResult = opts.onToolResult || null;
        _onSessionNamed = opts.onSessionNamed || null;
        _onBudgetAlert = opts.onBudgetAlert || null;
        _onDashboardUpdate = opts.onDashboardUpdate || null;
        _onActivityLog = opts.onActivityLog || null;
        _onHealthAlert = opts.onHealthAlert || null;
        _connect();
    }

    function _connect() {
        if (_reconnectTimer) { clearTimeout(_reconnectTimer); _reconnectTimer = null; }
        const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
        let url = proto + '//' + location.host + '/ws/chat';
        if (_token) url += '?token=' + encodeURIComponent(_token);
        _ws = new WebSocket(url);
        _ws.onopen = function() {
            _reconnectAttempt = 0;
            _connectionCallbacks.forEach(function(cb) { cb(true); });
        };
        _ws.onmessage = function(e) {
            try {
                const msg = JSON.parse(e.data);
                if (msg.type === 'chunk' && _onChunk) _onChunk(msg.data);
                else if (msg.type === 'tool' && _onTool) _onTool(msg.name);
                else if (msg.type === 'claude_tool' && _onClaudeTool) _onClaudeTool(msg.name);
                else if (msg.type === 'done' && _onDone) _onDone(msg);
                else if (msg.type === 'session_named' && _onSessionNamed) _onSessionNamed(msg);
                else if (msg.type === 'error' && _onError) _onError(msg.message);
                else if (msg.type === 'notification' && _onNotification) _onNotification(msg.text);
                else if (msg.type === 'plan' && _onPlan) _onPlan(msg.data);
                else if (msg.type === 'plan_step' && _onPlanStep) _onPlanStep(msg.data);
                else if (msg.type === 'plan_complete' && _onPlanComplete) _onPlanComplete(msg.data);
                else if (msg.type === 'parallel_plan' && _onParallelPlan) _onParallelPlan(msg.data);
                else if (msg.type === 'parallel_plan_complete' && _onParallelPlanComplete) _onParallelPlanComplete(msg.data);
                else if (msg.type === 'subagent_event' && _onSubagentEvent) _onSubagentEvent(msg.data);
                else if (msg.type === 'tool_done' && _onToolDone) _onToolDone(msg.data);
                else if (msg.type === 'tool_result' && _onToolResult) _onToolResult(msg.data);
                else if (msg.type === 'budget_alert' && _onBudgetAlert) _onBudgetAlert(msg);
                else if (msg.type === 'dashboard_update' && _onDashboardUpdate) _onDashboardUpdate(msg.section, msg.data);
                else if (msg.type === 'activity_log' && _onActivityLog) _onActivityLog(msg.data);
                else if (msg.type === 'health_alert' && _onHealthAlert) _onHealthAlert(msg);
            } catch(err) { console.error('WS parse error:', err); }
        };
        _ws.onclose = function() {
            _connectionCallbacks.forEach(function(cb) { cb(false); });
            _reconnectAttempt++;
            var delay = Math.min(1000 * Math.pow(2, _reconnectAttempt - 1), 30000);
            _reconnectTimer = setTimeout(_connect, delay);
        };
        _ws.onerror = function(err) { console.error('WS error:', err); };
    }

    function sendMessage(text, sessionId) {
        if (_ws && _ws.readyState === WebSocket.OPEN) {
            _ws.send(JSON.stringify({ type: 'message', content: text, session_id: sessionId || null }));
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

    function onBudgetAlert(cb) { _onBudgetAlert = cb; }

    function onDashboardUpdate(cb) { _onDashboardUpdate = cb; }

    async function postForm(endpoint, formData) {
        const headers = {};
        if (_token) headers['Authorization'] = 'Bearer ' + _token;
        const resp = await fetch(endpoint, { method: 'POST', headers: headers, body: formData });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    async function get(endpoint) {
        const resp = await fetch(endpoint, { headers: _authHeaders() });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    async function post(endpoint, body) {
        const resp = await fetch(endpoint, {
            method: 'POST',
            headers: _authHeaders(),
            body: body ? JSON.stringify(body) : undefined,
        });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    async function httpDelete(endpoint) {
        const resp = await fetch(endpoint, {
            method: 'DELETE',
            headers: _authHeaders(),
        });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    async function patch(endpoint, body) {
        const resp = await fetch(endpoint, {
            method: 'PATCH',
            headers: _authHeaders(),
            body: body ? JSON.stringify(body) : undefined,
        });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    async function put(endpoint, body) {
        const resp = await fetch(endpoint, {
            method: 'PUT',
            headers: _authHeaders(),
            body: body ? JSON.stringify(body) : undefined,
        });
        if (!resp.ok) throw await _httpError(resp);
        return resp.json();
    }

    return {
        connectChat, sendMessage, cancelMessage, isConnected, onConnectionChange,
        get, post, put, patch, postForm, httpDelete, delete: httpDelete, getToken, onNotification, onBudgetAlert, onDashboardUpdate,
    };
})();
