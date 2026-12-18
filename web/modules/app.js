/**
 * @module app | Main shell: 3-screen navigation, header, toasts
 * @screen * (shell)
 * @api /api/mode, /api/chat/model-selection, /api/weather, /api/health-check, /api/clear
 * @deps nx-utils, nx-api, chat, hub, settings, copilot, timeline
 */
window.NexusApp = (function() {
    var currentSection = 'chat';
    var MAIN_SCREENS = ['chat', 'hub', 'settings'];

    // Weather emoji lookup (was weather.js — 24 LOC dead module)
    var WEATHER_EMOJI = {
        '113':'\u2600\ufe0f','116':'\u26c5','119':'\u2601\ufe0f','122':'\u2601\ufe0f','143':'\ud83c\udf2b\ufe0f','176':'\ud83c\udf26\ufe0f','179':'\ud83c\udf28\ufe0f','182':'\ud83c\udf27\ufe0f',
        '185':'\ud83c\udf27\ufe0f','200':'\u26c8\ufe0f','227':'\u2744\ufe0f','230':'\u2744\ufe0f','248':'\ud83c\udf2b\ufe0f','260':'\ud83c\udf2b\ufe0f','263':'\ud83c\udf26\ufe0f','266':'\ud83c\udf26\ufe0f',
        '281':'\ud83c\udf27\ufe0f','284':'\ud83c\udf27\ufe0f','293':'\ud83c\udf26\ufe0f','296':'\ud83c\udf27\ufe0f','299':'\ud83c\udf27\ufe0f','302':'\ud83c\udf27\ufe0f','305':'\ud83c\udf27\ufe0f','308':'\ud83c\udf27\ufe0f',
        '311':'\ud83c\udf27\ufe0f','314':'\ud83c\udf27\ufe0f','317':'\ud83c\udf28\ufe0f','320':'\ud83c\udf28\ufe0f','323':'\ud83c\udf28\ufe0f','326':'\u2744\ufe0f','329':'\u2744\ufe0f','332':'\u2744\ufe0f',
        '335':'\u2744\ufe0f','338':'\u2744\ufe0f','350':'\ud83c\udf28\ufe0f','353':'\ud83c\udf26\ufe0f','356':'\ud83c\udf27\ufe0f','359':'\ud83c\udf27\ufe0f','362':'\ud83c\udf28\ufe0f','365':'\ud83c\udf28\ufe0f',
        '368':'\u2744\ufe0f','371':'\u2744\ufe0f','374':'\ud83c\udf28\ufe0f','377':'\ud83c\udf28\ufe0f','386':'\u26c8\ufe0f','389':'\u26c8\ufe0f','392':'\u26c8\ufe0f','395':'\u26c8\ufe0f'
    };

    // Legacy hash → screen mapping
    var SECTION_TO_SCREEN = {
        home: { screen: 'hub' },
        orchestrator: { screen: 'hub', hint: 'orchestrator' },
        macros: { screen: 'hub', hint: 'macros' }, prompts: { screen: 'hub', hint: 'prompts' },
        tools: { screen: 'hub', hint: 'tools' }, marketplace: { screen: 'hub', hint: 'marketplace' },
        apps: { screen: 'hub', hint: 'apps' },
        soul: { screen: 'hub', hint: 'soul' }, sessions: { screen: 'hub', hint: 'sessions' },
        graph: { screen: 'hub', hint: 'graph' }, mood: { screen: 'hub', hint: 'mood' },
        'claude-settings': { screen: 'settings', hint: 'claude' },
        'codex-settings': { screen: 'settings', hint: 'codex' },
        'cursor-settings': { screen: 'settings', hint: 'cursor' },
        'github-settings': { screen: 'settings', hint: 'github' },
        models: { screen: 'settings', hint: 'models' },
        hooks: { screen: 'settings', hint: 'hooks' },
        pipelines: { screen: 'settings', hint: 'pipelines' },
    };

    // Chat model selector state
    var _chatModelSelection = { provider: '', model: '' };
    var _chatModeSynced = false;
    var _chatModelOptionsPromise = null;
    var _chatModelSelectionLoadPromise = null;
    var _chatModelSelectionSavePromise = Promise.resolve();

    function init() {
        // Footer nav
        document.querySelectorAll('.footer-tab').forEach(function(tab) {
            tab.addEventListener('click', function(e) { e.preventDefault(); navigate(this.dataset.section); });
        });

        // Logo → hub
        var logo = document.getElementById('logo-home');
        logo.addEventListener('click', function() { navigate('hub'); });
        logo.style.cursor = 'pointer';

        _loadChatModelSelectionFromApi();

        // Connection dot
        var dot = document.getElementById('connection-dot');
        NexusAPI.onConnectionChange(function(on) {
            dot.className = 'conn-dot ' + (on ? 'connected' : 'disconnected');
            dot.title = on ? 'Connected' : 'Disconnected';
        });

        // WebSocket
        NexusAPI.connectChat({
            onChunk:              function(d) { NexusChat.onChunk(d); },
            onTool:               function(d) { NexusChat.onTool(d); },
            onClaudeTool:         function(d) { NexusChat.onClaudeTool(d); },
            onDone:               function(d) { NexusChat.onDone(d); },
            onSessionNamed:       function(d) { NexusChat.onSessionNamed(d); },
            onError:              function(d) { NexusChat.onError(d); },
            onPlan:               function(d) { NexusChat.onPlan(d); },
            onPlanStep:           function(d) { NexusChat.onPlanStep(d); },
            onPlanComplete:       function(d) { NexusChat.onPlanComplete(d); },
            onParallelPlan:       function(d) { NexusChat.onParallelPlan(d); },
            onParallelPlanComplete: function(d) { NexusChat.onParallelPlanComplete(d); },
            onSubagentEvent:      function(d) { NexusChat.onSubagentEvent(d); },
            onToolDone:           function(d) { NexusChat.onToolDone(d); },
            onToolResult:         function(d) { NexusChat.onToolResult(d); },
            onDashboardUpdate:    function(s, d) { NexusDashboard.handleDashboardUpdate(s, d); },
            onRouterDecision:     function(d) { NexusChat.onRouterDecision(d); },
        });

        NexusAPI.onNotification(function(text) {
            _showToast(text);
            if (currentSection === 'chat') NexusChat.onNotification(text);
        });

        if (window.NexusCopilot) {
            NexusCopilot.initProactive(function(msg) {
                if (currentSection !== 'chat') navigate('chat');
                setTimeout(function() { NexusChat.sendQuickAction(msg); }, 150);
            });
        }

        // Hash routing
        window.addEventListener('hashchange', function() { _navigateFromHash(location.hash.slice(1) || 'chat'); });

        // Header
        _updateTime();
        setInterval(_updateTime, 60000);
        setTimeout(_updateWeather, 3000);
        setInterval(_updateWeather, 30 * 60000);

        // Initial route
        _navigateFromHash(location.hash.slice(1) || 'chat');
    }

    function _navigateFromHash(hash) {
        if (MAIN_SCREENS.includes(hash)) { navigate(hash); return; }
        var m = SECTION_TO_SCREEN[hash];
        navigate(m ? m.screen : 'chat', m ? m.hint : undefined);
    }

    function navigate(section, hint) {
        if (!MAIN_SCREENS.includes(section)) {
            var m = SECTION_TO_SCREEN[section];
            if (m) { navigate(m.screen, m.hint); return; }
            return;
        }
        currentSection = section;
        location.hash = '#' + section;
        document.querySelectorAll('.footer-tab').forEach(function(t) { t.classList.toggle('active', t.dataset.section === section); });

        var content = document.getElementById('content');
        content.innerHTML = '';
        if (section === 'chat') { NexusChat.render(content); _injectModeSelector(content); }
        else if (section === 'hub') NexusHub.render(content, hint || null);
        else if (section === 'settings') NexusSettings.render(content, hint || null);
    }

    function _normalizeChatModelSelection(raw) {
        return {
            provider: raw && raw.provider ? String(raw.provider).trim() : '',
            model: raw && raw.model ? String(raw.model).trim() : '',
        };
    }

    function _loadChatModelSelectionFromApi(forceRefresh) {
        if (_chatModelSelectionLoadPromise && !forceRefresh) return _chatModelSelectionLoadPromise;
        _chatModelSelectionLoadPromise = NexusAPI.get('/api/chat/model-selection')
            .then(function(data) {
                _chatModelSelection = _normalizeChatModelSelection(data || {});
                return _chatModelSelection;
            })
            .catch(function() {
                _chatModelSelection = { provider: '', model: '' };
                return _chatModelSelection;
            });
        return _chatModelSelectionLoadPromise;
    }

    function _saveChatModelSelectionToApi(selection) {
        var next = _normalizeChatModelSelection(selection || {});
        var payload = {
            provider: next.provider,
            model: next.model,
        };
        _chatModelSelectionSavePromise = _chatModelSelectionSavePromise
            .catch(function() {})
            .then(function() {
                return NexusAPI.put('/api/chat/model-selection', payload);
            });
        return _chatModelSelectionSavePromise;
    }

    function _syncChatModeToAuto() {
        if (_chatModeSynced) return;
        _chatModeSynced = true;
        NexusAPI.post('/api/mode', { mode: 'auto' }).catch(function() { _chatModeSynced = false; });
    }

    function _packModelValue(provider, model) {
        return String(provider || '') + '||' + String(model || '');
    }

    function _unpackModelValue(value) {
        var raw = String(value || '');
        var idx = raw.indexOf('||');
        if (idx <= 0) return null;
        var provider = raw.slice(0, idx).trim();
        var model = raw.slice(idx + 2).trim();
        if (!provider || !model) return null;
        return { provider: provider, model: model };
    }

    function _fetchChatModelOptions() {
        if (_chatModelOptionsPromise) return _chatModelOptionsPromise;
        _chatModelOptionsPromise = NexusAPI.get('/api/models').then(function(data) {
            var providers = (data && data.providers) || {};
            var options = [];
            Object.keys(providers).sort().forEach(function(providerName) {
                var p = providers[providerName] || {};
                var uniq = {};
                var heavy = (p.chains && p.chains.chat) || [];
                var light = (p.chains_light && p.chains_light.chat) || [];
                var modelContexts = p.model_contexts || {};
                heavy.concat(light).forEach(function(modelName) {
                    if (modelName) uniq[String(modelName)] = 1;
                });
                Object.keys(uniq)
                    .sort(function(a, b) { return a.localeCompare(b); })
                    .forEach(function(modelName) {
                        options.push({
                            provider: providerName,
                            model: modelName,
                            context_window: Number(modelContexts[modelName] || 0),
                        });
                    });
            });
            return options;
        }).catch(function() {
            return [];
        });
        return _chatModelOptionsPromise;
    }

    function _setModelIndicator(indicatorEl, selection) {
        if (!indicatorEl) return;
        indicatorEl.className = 'chat-model-indicator';
        if (selection && selection.provider && selection.model) {
            indicatorEl.classList.add('manual');
            indicatorEl.textContent = 'MANUAL: ' + selection.provider + ' / ' + selection.model;
            return;
        }
        indicatorEl.classList.add('auto');
        indicatorEl.textContent = 'AUTO';
    }

    function _injectModeSelector(content) {
        var chatPage = content.querySelector('.chat-page');
        if (!chatPage) return;
        var row = NX.el('div', 'chat-mode-row');
        row.innerHTML = '<div class="chat-model-picker">' +
            '<label class="chat-model-label" for="chat-model-selector">Model</label>' +
            '<select id="chat-model-selector" class="chat-model-select">' +
                '<option value="__loading__">Loading models...</option>' +
            '</select>' +
            '<span class="chat-model-indicator auto" id="chat-model-indicator">AUTO</span>' +
            '</div>';
        chatPage.insertBefore(row, chatPage.firstChild);

        var select = row.querySelector('#chat-model-selector');
        var indicator = row.querySelector('#chat-model-indicator');
        _syncChatModeToAuto();
        _setModelIndicator(indicator, _chatModelSelection);

        Promise.all([
            _loadChatModelSelectionFromApi(),
            _fetchChatModelOptions()
        ]).then(function(results) {
            if (!select) return;
            var loadedSelection = _normalizeChatModelSelection(results[0] || {});
            _chatModelSelection = loadedSelection;
            var options = results[1] || [];
            select.innerHTML = '';

            var autoOpt = NX.el('option');
            autoOpt.value = '__auto__';
            autoOpt.textContent = 'Auto (router models + providers)';
            select.appendChild(autoOpt);

            if (!options.length) {
                select.value = '__auto__';
                _setModelIndicator(indicator, null);
                return;
            }

            var grouped = {};
            options.forEach(function(item) {
                if (!grouped[item.provider]) grouped[item.provider] = [];
                grouped[item.provider].push(item);
            });
            Object.keys(grouped).sort().forEach(function(providerName) {
                var group = NX.el('optgroup');
                group.label = providerName;
                grouped[providerName].forEach(function(item) {
                    var opt = NX.el('option');
                    opt.value = _packModelValue(item.provider, item.model);
                    var ctxLabel = item.context_window ? ('  ' + Math.round(item.context_window / 1000) + 'K') : '';
                    opt.textContent = item.model + ctxLabel;
                    group.appendChild(opt);
                });
                select.appendChild(group);
            });

            var selected = '__auto__';
            if (_chatModelSelection.provider && _chatModelSelection.model) {
                var manualValue = _packModelValue(_chatModelSelection.provider, _chatModelSelection.model);
                if (select.querySelector('option[value=\"' + CSS.escape(manualValue) + '\"]')) {
                    selected = manualValue;
                } else {
                    _chatModelSelection = { provider: '', model: '' };
                    _saveChatModelSelectionToApi(_chatModelSelection).catch(function() {});
                }
            }
            select.value = selected;
            _setModelIndicator(indicator, _chatModelSelection);
        });

        select.addEventListener('change', function() {
            if (this.value === '__auto__') {
                _chatModelSelection = { provider: '', model: '' };
                _saveChatModelSelectionToApi(_chatModelSelection).catch(function() {
                    _showToast('Failed to save model selection');
                });
                _syncChatModeToAuto();
                _setModelIndicator(indicator, null);
                _showToast('Model: auto routing');
                return;
            }

            var parsed = _unpackModelValue(this.value);
            if (!parsed) {
                _chatModelSelection = { provider: '', model: '' };
                _saveChatModelSelectionToApi(_chatModelSelection).catch(function() {});
                _setModelIndicator(indicator, null);
                return;
            }

            _chatModelSelection = parsed;
            _saveChatModelSelectionToApi(parsed).catch(function() {
                _showToast('Failed to save model selection');
            });
            _syncChatModeToAuto();
            _setModelIndicator(indicator, parsed);
            _showToast('Model: ' + parsed.model + ' (' + parsed.provider + ')');
        });
    }

    // Header
    function _updateTime() {
        var el = document.getElementById('header-time');
        if (el) el.textContent = new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
    }

    function _updateWeather() {
        NexusAPI.get('/api/weather').then(function(d) {
            var el = document.getElementById('header-weather');
            if (!el) return;
            var emoji = WEATHER_EMOJI[String(d.weather_code)] || '\ud83c\udf21\ufe0f';
            el.innerHTML = '<span class="weather-emoji">' + emoji + '</span><span class="weather-temp">' + d.temp_c + '</span>';
        }).catch(function() {});
    }

    // Toasts
    function _showToast(text) {
        var c = document.getElementById('toast-container');
        if (!c) { c = NX.el('div'); c.id = 'toast-container'; document.body.appendChild(c); }
        var toast = NX.el('div', 'notification-toast');
        toast.textContent = text;
        toast.onclick = function() { _dismiss(toast); };
        c.appendChild(toast);
        requestAnimationFrame(function() { toast.classList.add('visible'); });
        setTimeout(function() { _dismiss(toast); }, 8000);
    }

    function _dismiss(t) {
        t.classList.remove('visible');
        t.classList.add('hiding');
        setTimeout(function() { if (t.parentNode) t.parentNode.removeChild(t); }, 300);
    }

    // Global keyboard shortcuts
    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' && window.NexusTimeline) NexusTimeline.close();

        // Skip shortcuts when typing in input/textarea
        var tag = (document.activeElement || {}).tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;

        if (e.ctrlKey || e.metaKey) {
            if (e.key === 'n' || e.key === 'N') {
                // Ctrl+N: new chat session
                e.preventDefault();
                if (window.NexusChat && NexusChat.newSession) NexusChat.newSession();
                navigate('chat');
            } else if (e.key === '1') {
                e.preventDefault(); navigate('chat');
            } else if (e.key === '2') {
                e.preventDefault(); navigate('hub');
            } else if (e.key === '3') {
                e.preventDefault(); navigate('settings');
            }
        }
    });

    document.addEventListener('DOMContentLoaded', init);

    return {
        navigate: navigate,
        currentSection: function() { return currentSection; },
        showToast: _showToast
    };
})();
