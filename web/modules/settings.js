/**
 * @module settings | Settings page with 7 horizontal tabs
 * @screen settings
 * @deps nx-utils, cli-settings, models, dashboard
 */
window.NexusSettings = (function() {
    var TABS = [
        { id: 'claude',   label: 'Claude',    renderer: function(c) { NexusClaudeSettings.render(c); } },
        { id: 'codex',    label: 'Codex',     renderer: function(c) { NexusCodexSettings.render(c); } },
        { id: 'cursor',   label: 'Cursor',    renderer: function(c) { NexusCursorSettings.render(c); } },
        { id: 'github',   label: 'GitHub',    renderer: function(c) { NexusGitHubSettings.render(c); } },
        { id: 'models',   label: 'Модели',    renderer: function(c) { NexusModels.render(c); } },
        { id: 'hooks',    label: 'Хуки',      renderer: function(c) { NexusDashboard.renderHooks(c); } },
        { id: 'pipelines',label: 'Пайплайны', renderer: function(c) { NexusDashboard.renderPipelines(c); } },
    ];

    var _activeTab = 'claude';

    function render(container, hintTab) {
        if (hintTab) _activeTab = hintTab;
        var page = NX.el('div', 'settings-page');
        var tabBar = NX.el('div', 'settings-tabs');

        TABS.forEach(function(tab) {
            var btn = NX.el('button', 'settings-tab-btn' + (tab.id === _activeTab ? ' active' : ''));
            btn.textContent = tab.label;
            btn.dataset.tabId = tab.id;
            btn.onclick = function() { _activeTab = tab.id; _renderTab(page, tabBar); };
            tabBar.appendChild(btn);
        });
        page.appendChild(tabBar);

        var panel = NX.el('div', 'settings-panel');
        panel.id = 'settings-active-panel';
        page.appendChild(panel);
        container.appendChild(page);
        _renderTab(page, tabBar);
    }

    function _renderTab(page, tabBar) {
        tabBar.querySelectorAll('.settings-tab-btn').forEach(function(b) { b.classList.toggle('active', b.dataset.tabId === _activeTab); });
        var panel = page.querySelector('#settings-active-panel');
        panel.innerHTML = '';
        var tab = TABS.find(function(t) { return t.id === _activeTab; });
        if (tab) {
            try { tab.renderer(panel); }
            catch (e) { panel.innerHTML = NX.error(e.message || 'Unknown error'); }
        }
    }

    return { render: render };
})();
