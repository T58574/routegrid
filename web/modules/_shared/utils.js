/**
 * @module nx-utils | Shared utilities for all NEXUS modules
 * Eliminates duplicated _esc, _fmtTokens, _card, _badge, _btn across 8+ files
 */
window.NX = window.NX || {};

NX.esc = function(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
};

NX.fmtTokens = function(n) {
    if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M';
    if (n >= 1e3) return Math.round(n / 1e3) + 'K';
    return String(Math.round(n));
};

NX.fmtTime = function(ms) {
    if (ms < 1000) return ms + 'ms';
    return (ms / 1000).toFixed(1) + 's';
};

NX.fmtDate = function(dateStr) {
    if (!dateStr) return '';
    var d = new Date(dateStr);
    return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
};

NX.fmtDateTime = function(dateStr) {
    if (!dateStr) return '';
    var d = new Date(dateStr);
    return d.toLocaleDateString('ru-RU') + ' ' + d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
};

// DOM helpers
NX.el = function(tag, cls, html) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (html) el.innerHTML = html;
    return el;
};

NX.card = function(title, cssClass) {
    var el = document.createElement('div');
    el.className = cssClass || 'claude-card';
    var header = document.createElement('div');
    header.className = (cssClass || 'claude-card') + '-header';
    header.textContent = title;
    var body = document.createElement('div');
    body.className = (cssClass || 'claude-card') + '-body';
    el.appendChild(header);
    el.appendChild(body);
    return { el: el, header: header, body: body };
};

NX.badge = function(text, cls) {
    var span = document.createElement('span');
    span.className = 'nx-badge' + (cls ? ' ' + cls : '');
    span.textContent = text;
    return span;
};

NX.loading = function(text) {
    return '<div style="text-align:center;padding:40px;color:var(--text-muted)">' + (text || 'Загрузка...') + '</div>';
};

NX.error = function(text) {
    return '<div style="text-align:center;padding:40px;color:var(--red)">' + NX.esc(text || 'Ошибка') + '</div>';
};

// Debounced save helper — returns a function that debounces calls
NX.debounce = function(fn, ms) {
    var timer = null;
    return function() {
        var args = arguments;
        var ctx = this;
        if (timer) clearTimeout(timer);
        timer = setTimeout(function() { fn.apply(ctx, args); }, ms || 500);
    };
};

// Normalize model list (used by all CLI settings)
NX.normalizeModelList = function(raw) {
    if (!Array.isArray(raw)) return [];
    var seen = {};
    var out = [];
    raw.forEach(function(item) {
        var id = '', label = '', isDefault = false;
        if (typeof item === 'string') {
            id = item.trim();
            label = id;
        } else if (item && typeof item === 'object') {
            id = String(item.id || item.model || '').trim();
            label = String(item.label || item.displayName || id).trim();
            isDefault = Boolean(item.is_default || item.isDefault);
        }
        if (!id || seen[id]) return;
        seen[id] = true;
        out.push({ id: id, label: label || id, is_default: isDefault });
    });
    return out;
};
