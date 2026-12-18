/**
 * @module hub | Hub screen with card grid + full-page sub-views
 * @screen hub
 * @api none (delegates to sub-modules)
 * @deps nx-utils, nx-api, dashboard, macros, prompts, marketplace, soul, sessions, graph
 */
window.NexusHub = (function() {
    var HUB_CATEGORIES = [
        {
            label: 'Инструменты',
            items: [
                { id: 'macros',      icon: '⚡', label: 'Макросы',      renderer: function(c) { NexusMacros.render(c); } },
                { id: 'prompts',     icon: '▶',  label: 'Промпты',      renderer: function(c) { NexusPrompts.render(c); } },
                { id: 'tools',       icon: '🛠', label: 'Инструменты',  renderer: function(c) { NexusDashboard.renderTools(c); } },
                { id: 'marketplace', icon: '🏪', label: 'Маркетплейс',  renderer: function(c) { NexusMarketplace.render(c); } },
                { id: 'apps',        icon: '📦', label: 'Приложения',   renderer: function(c) { NexusDashboard.renderApps(c); } }
            ]
        },
        {
            label: 'Данные',
            items: [
                { id: 'soul',        icon: '👻', label: 'Душа',         renderer: function(c) { NexusSoul.render(c); } },
                { id: 'sessions',    icon: '📂', label: 'Сессии',       renderer: function(c) { NexusSessions.render(c); } },
                { id: 'graph',       icon: '🔗', label: 'Граф',         renderer: function(c) { NexusGraph.render(c); } }
            ]
        }
    ];

    var _container = null;
    var _activeId = null;

    function render(container, hintSection) {
        _container = container;
        if (hintSection) {
            _openDetail(hintSection);
        } else {
            _renderIndex();
        }
    }

    function _renderIndex() {
        _activeId = null;
        _container.innerHTML = '';

        var page = NX.el('div', 'hub-index');

        var qb = NX.el('div', 'hub-quick-actions');
        qb.innerHTML =
            '<button class="hub-quick-btn" data-action="clear-context">' +
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg><span>Сброс</span>' +
            '</button>' +
            '<button class="hub-quick-btn" data-action="timeline">' +
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg><span>Timeline</span>' +
            '</button>';
        qb.onclick = function(e) {
            var btn = e.target.closest('.hub-quick-btn');
            if (!btn) return;
            if (btn.dataset.action === 'clear-context') {
                NexusAPI.post('/api/clear').then(function() { NexusChat.clearChat(); NexusApp.showToast('Контекст сброшен'); })
                    .catch(function() { NexusApp.showToast('Ошибка сброса'); });
            } else if (btn.dataset.action === 'timeline') {
                NexusTimeline.toggle();
            }
        };
        page.appendChild(qb);

        HUB_CATEGORIES.forEach(function(cat) {
            var section = NX.el('div', 'hub-section');
            section.innerHTML = '<div class="hub-section-label">' + NX.esc(cat.label) + '</div>';

            var grid = NX.el('div', 'hub-grid');
            cat.items.forEach(function(item) {
                var card = NX.el('button', 'hub-card');
                card.innerHTML = '<span class="hub-card-icon">' + item.icon + '</span><span class="hub-card-label">' + NX.esc(item.label) + '</span>';
                card.onclick = function() { _openDetail(item.id); };
                grid.appendChild(card);
            });

            section.appendChild(grid);
            page.appendChild(section);
        });

        _container.appendChild(page);
    }

    function _openDetail(id) {
        var item = _findItem(id);
        if (!item) { _renderIndex(); return; }

        _activeId = id;
        _container.innerHTML = '';

        var page = NX.el('div', 'hub-detail');

        var header = NX.el('div', 'hub-detail-header');
        header.innerHTML =
            '<button class="hub-back-btn">' +
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>' +
            '</button>' +
            '<span class="hub-detail-icon">' + item.icon + '</span>' +
            '<span class="hub-detail-title">' + NX.esc(item.label) + '</span>';

        header.querySelector('.hub-back-btn').onclick = function() { _renderIndex(); };
        page.appendChild(header);

        var body = NX.el('div', 'hub-detail-body');
        try { item.renderer(body); } catch (e) { body.innerHTML = NX.error('Ошибка: ' + (e.message || '')); }
        page.appendChild(body);

        _container.appendChild(page);
    }

    function _findItem(id) {
        for (var ci = 0; ci < HUB_CATEGORIES.length; ci++) {
            var items = HUB_CATEGORIES[ci].items;
            for (var ii = 0; ii < items.length; ii++) {
                if (items[ii].id === id) return items[ii];
            }
        }
        return null;
    }

    return { render: render };
})();
