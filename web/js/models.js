window.NexusModels = (function() {
    'use strict';

    var _container = null;
    var _currentTab = 'overview';
    var _liveData = null;
    var _configData = null;
    var _dirty = false;
    var _refreshTimer = null;

    // ── Utilities ─────────────────────────────────────────────────────────────

    function _esc(str) {
        var el = document.createElement('span');
        el.textContent = str;
        return el.innerHTML;
    }

    function _createCard(title) {
        var card = document.createElement('div');
        card.className = 'card';
        var header = document.createElement('div');
        header.className = 'card-header';
        var h3 = document.createElement('h3');
        h3.textContent = title;
        header.appendChild(h3);
        card.appendChild(header);
        var body = document.createElement('div');
        body.className = 'card-body';
        card.appendChild(body);
        return { card: card, header: header, body: body };
    }

    function _loading(body) {
        body.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
    }

    function _error(body, msg) {
        body.innerHTML = '<div class="error-msg">' + _esc(msg || 'Error') + '</div>';
    }

    function _progressBar(pct, thresholds) {
        var wrap = document.createElement('div');
        wrap.className = 'progress-bar';
        var fill = document.createElement('div');
        fill.className = 'progress-fill';
        if (thresholds) {
            fill.classList.add(pct >= 85 ? 'red' : pct >= 60 ? 'yellow' : 'green');
        } else {
            fill.classList.add('cyan');
        }
        fill.style.width = Math.min(pct, 100) + '%';
        wrap.appendChild(fill);
        return wrap;
    }

    function _badge(text, cls) {
        var span = document.createElement('span');
        span.className = 'mdl-badge' + (cls ? ' ' + cls : '');
        span.textContent = text;
        return span;
    }

    function _tierBadge(tier) {
        var cls = tier === 1 ? 'mdl-tier-1' : tier === 2 ? 'mdl-tier-2' : 'mdl-tier-3';
        return _badge('T' + tier, cls);
    }

    function _ctxLabel(ctx) {
        if (!ctx) return '?';
        if (ctx >= 1000000) return (ctx / 1000000).toFixed(0) + 'M';
        if (ctx >= 1000) return Math.round(ctx / 1000) + 'K';
        return String(ctx);
    }

    function _btn(text, cls, onClick) {
        var b = document.createElement('button');
        b.className = cls || 'crud-btn-submit';
        b.textContent = text;
        if (onClick) b.addEventListener('click', onClick);
        return b;
    }

    function _toast(text) {
        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast(text);
    }

    // ── Public entry ──────────────────────────────────────────────────────────

    function render(container) {
        _container = container;
        container.innerHTML = '';

        var header = document.createElement('h2');
        header.className = 'section-title';
        header.textContent = 'Модели и провайдеры';
        container.appendChild(header);

        // Tab bar
        var tabBar = document.createElement('div');
        tabBar.className = 'mdl-tabs';
        var tabs = [
            { id: 'overview', label: 'Обзор' },
            { id: 'providers', label: 'Провайдеры' },
            { id: 'routing', label: 'Маршрутизация' },
            { id: 'yaml', label: 'YAML' }
        ];
        tabs.forEach(function(t) {
            var btn = document.createElement('button');
            btn.className = 'mdl-tab' + (t.id === _currentTab ? ' active' : '');
            btn.textContent = t.label;
            btn.dataset.tab = t.id;
            btn.addEventListener('click', function() { _switchTab(t.id); });
            tabBar.appendChild(btn);
        });
        container.appendChild(tabBar);

        var panel = document.createElement('div');
        panel.className = 'mdl-panel';
        panel.id = 'mdl-panel';
        container.appendChild(panel);

        _switchTab(_currentTab);
    }

    function _switchTab(tab) {
        if (_dirty && tab !== _currentTab) {
            if (!confirm('Unsaved changes will be lost. Continue?')) return;
            _dirty = false;
        }
        _currentTab = tab;

        // Update tab bar
        var btns = _container.querySelectorAll('.mdl-tab');
        btns.forEach(function(b) { b.classList.toggle('active', b.dataset.tab === tab); });

        // Stop auto-refresh
        if (_refreshTimer) { clearInterval(_refreshTimer); _refreshTimer = null; }

        var panel = document.getElementById('mdl-panel');
        panel.innerHTML = '';

        switch (tab) {
            case 'overview':  _renderOverview(panel); break;
            case 'providers': _renderProviders(panel); break;
            case 'routing':   _renderRouting(panel); break;
            case 'yaml':      _renderYaml(panel); break;
        }
    }

    // ── Data loading ──────────────────────────────────────────────────────────

    function _loadLive() {
        return NexusAPI.get('/api/models');
    }

    function _loadConfig() {
        return NexusAPI.get('/api/models/config');
    }

    function _saveYaml(yamlStr) {
        return _putConfig({ yaml: yamlStr });
    }

    function _saveConfig(config) {
        return _putConfig({ config: config });
    }

    function _putConfig(body) {
        return fetch('/api/models/config', {
            method: 'PUT',
            headers: Object.assign({ 'Content-Type': 'application/json' },
                NexusAPI.getToken() ? { 'Authorization': 'Bearer ' + NexusAPI.getToken() } : {}),
            body: JSON.stringify(body),
        }).then(function(resp) {
            if (!resp.ok) {
                return resp.json().then(function(data) {
                    var err = new Error('HTTP ' + resp.status);
                    err.detail = data.detail || data;
                    throw err;
                }).catch(function(e) {
                    if (e.detail) throw e;
                    throw new Error('HTTP ' + resp.status);
                });
            }
            return resp.json();
        });
    }

    function _validateYaml(yamlStr) {
        return NexusAPI.post('/api/models/validate', { yaml: yamlStr });
    }

    // ── Tab 1: Overview ───────────────────────────────────────────────────────

    function _renderOverview(panel) {
        // Top health bar
        var healthBar = document.createElement('div');
        healthBar.className = 'mdl-health-bar';
        healthBar.id = 'mdl-health-bar';

        var dotsRow = document.createElement('div');
        dotsRow.className = 'mdl-health-dots';
        dotsRow.id = 'mdl-health-dots';
        healthBar.appendChild(dotsRow);

        var barActions = document.createElement('div');
        barActions.className = 'mdl-health-actions';

        var lastCheckEl = document.createElement('span');
        lastCheckEl.className = 'mdl-last-check';
        lastCheckEl.id = 'mdl-last-check';
        barActions.appendChild(lastCheckEl);

        var testAllBtn = _btn('Test All', 'crud-btn-submit mdl-btn-sm', function() {
            _runTestAll(testAllBtn);
        });
        barActions.appendChild(testAllBtn);

        var reloadBtn = _btn('Reload Config', 'crud-btn-submit mdl-btn-sm mdl-btn-outline', function() {
            reloadBtn.disabled = true;
            reloadBtn.textContent = '...';
            NexusAPI.post('/api/models/reload').then(function() {
                reloadBtn.textContent = 'OK';
                setTimeout(function() { reloadBtn.textContent = 'Reload Config'; reloadBtn.disabled = false; }, 1500);
                _fetchOverview(panel);
            }).catch(function() {
                reloadBtn.textContent = 'Error';
                setTimeout(function() { reloadBtn.textContent = 'Reload Config'; reloadBtn.disabled = false; }, 2000);
            });
        });
        barActions.appendChild(reloadBtn);
        healthBar.appendChild(barActions);
        panel.appendChild(healthBar);

        // Provider cards
        var cardsWrap = document.createElement('div');
        cardsWrap.className = 'mdl-provider-cards';
        cardsWrap.id = 'mdl-provider-cards';
        panel.appendChild(cardsWrap);

        // Routing section
        var routingSection = document.createElement('div');
        routingSection.id = 'mdl-routing-section';
        panel.appendChild(routingSection);

        _fetchOverview(panel);
        _refreshTimer = setInterval(function() { _fetchOverview(panel); }, 30000);
    }

    function _fetchOverview(panel) {
        _loadLive().then(function(data) {
            _liveData = data;
            var providers = data.providers || {};
            var routing = data.routing || {};
            var routingLight = data.routing_light || {};
            var metadata = data.model_metadata || {};
            var provNames = Object.keys(providers);

            // ── Health dots ──
            var dotsEl = document.getElementById('mdl-health-dots');
            if (dotsEl) {
                dotsEl.innerHTML = '';
                provNames.forEach(function(name) {
                    var p = providers[name];
                    var dot = document.createElement('span');
                    dot.className = 'mdl-hdot' + (p.available && !p.on_cooldown ? ' ok' : p.on_cooldown ? ' cool' : ' bad');
                    dot.title = name + ': ' + (p.on_cooldown ? 'cooldown' : p.available ? 'ok' : 'unavailable');
                    dotsEl.appendChild(dot);
                    var label = document.createElement('span');
                    label.className = 'mdl-hdot-label';
                    label.textContent = name;
                    dotsEl.appendChild(label);
                });
            }
            var checkEl = document.getElementById('mdl-last-check');
            if (checkEl) checkEl.textContent = 'Updated ' + new Date().toLocaleTimeString();

            // ── Provider cards ──
            var cardsEl = document.getElementById('mdl-provider-cards');
            if (!cardsEl) return;
            cardsEl.innerHTML = '';

            provNames.forEach(function(name) {
                var p = providers[name];
                var allModels = _collectModels(p.chains, p.chains_light);
                var heavyCount = _countChainModels(p.chains);
                var lightCount = _countChainModels(p.chains_light);

                var card = document.createElement('div');
                card.className = 'mdl-pcard';

                // Card header
                var cardHead = document.createElement('div');
                cardHead.className = 'mdl-pcard-head';

                var statusDot = document.createElement('span');
                var dotCls = p.available && !p.on_cooldown ? 'active' : p.on_cooldown ? 'cooldown' : 'inactive';
                statusDot.className = 'mdl-pcard-dot ' + dotCls;
                cardHead.appendChild(statusDot);

                var nameEl = document.createElement('span');
                nameEl.className = 'mdl-pcard-name';
                nameEl.textContent = name;
                cardHead.appendChild(nameEl);

                var badges = document.createElement('span');
                badges.className = 'mdl-pcard-badges';
                if (p.on_cooldown) badges.appendChild(_badge('cooldown', 'mdl-badge-red'));
                if (p.supports_tools) badges.appendChild(_badge('tools', 'mdl-badge-dim'));
                if (p.supports_streaming) badges.appendChild(_badge('stream', 'mdl-badge-dim'));
                cardHead.appendChild(badges);
                card.appendChild(cardHead);

                // Model count
                var countEl = document.createElement('div');
                countEl.className = 'mdl-pcard-meta';
                countEl.textContent = allModels.length + ' models' +
                    (heavyCount ? ' (' + heavyCount + ' heavy' + (lightCount ? ', ' + lightCount + ' light' : '') + ')' : '');
                card.appendChild(countEl);

                // Quota bar
                if (typeof p.quota === 'number') {
                    var qRow = document.createElement('div');
                    qRow.className = 'mdl-quota-row';
                    qRow.innerHTML = '<span>Quota used</span><span>' + Math.round(p.quota * 100) + '%</span>';
                    card.appendChild(qRow);
                    card.appendChild(_progressBar(p.quota * 100, true));
                }

                // Test button + result
                var testRow = document.createElement('div');
                testRow.className = 'mdl-pcard-test-row';
                var firstHeavy = _firstHeavyModel(p.chains);
                var testBtn = _btn('Test', 'crud-btn-submit mdl-btn-sm', function() {
                    if (!firstHeavy) { _toast('No models to test for ' + name); return; }
                    _runModelTest(name, firstHeavy, testResult, testBtn);
                });
                testBtn.title = firstHeavy ? 'Test with ' + firstHeavy : 'No models';
                testRow.appendChild(testBtn);
                var testResult = document.createElement('span');
                testResult.className = 'mdl-pcard-test-result';
                testRow.appendChild(testResult);
                card.appendChild(testRow);

                // Collapsible models table
                if (allModels.length) {
                    var toggleBtn = document.createElement('button');
                    toggleBtn.className = 'mdl-pcard-toggle';
                    toggleBtn.textContent = 'Show models (' + allModels.length + ')';
                    var modelsTable = document.createElement('div');
                    modelsTable.className = 'mdl-pcard-models hidden';

                    allModels.forEach(function(m) {
                        var mRow = document.createElement('div');
                        mRow.className = 'mdl-model-row';
                        var mName = document.createElement('span');
                        mName.className = 'mdl-model-name';
                        mName.textContent = m.name;
                        mRow.appendChild(mName);
                        var meta = metadata[m.name];
                        if (meta) {
                            if (meta.tier) mRow.appendChild(_tierBadge(meta.tier));
                            if (meta.context_window) mRow.appendChild(_badge(_ctxLabel(meta.context_window), 'mdl-badge-ctx'));
                        }
                        var tasks = document.createElement('span');
                        tasks.className = 'mdl-model-tasks';
                        m.tasks.forEach(function(t) {
                            var tb = document.createElement('span');
                            tb.className = 'mdl-task-dot';
                            tb.title = t;
                            tb.textContent = t.charAt(0).toUpperCase();
                            tasks.appendChild(tb);
                        });
                        mRow.appendChild(tasks);
                        modelsTable.appendChild(mRow);
                    });

                    toggleBtn.addEventListener('click', function() {
                        var hidden = modelsTable.classList.toggle('hidden');
                        toggleBtn.textContent = (hidden ? 'Show' : 'Hide') + ' models (' + allModels.length + ')';
                    });
                    card.appendChild(toggleBtn);
                    card.appendChild(modelsTable);
                }

                cardsEl.appendChild(card);
            });

            // ── Routing section ──
            var routingEl = document.getElementById('mdl-routing-section');
            if (!routingEl) return;
            routingEl.innerHTML = '';

            var rc = _createCard('Маршрутизация');
            var table = document.createElement('table');
            table.className = 'mdl-routing-table';
            var thead = document.createElement('thead');
            thead.innerHTML = '<tr><th>Task</th><th>Heavy</th><th>Light</th></tr>';
            table.appendChild(thead);
            var tbody = document.createElement('tbody');

            var taskTypes = ['chat', 'coding', 'reasoning', 'vision', 'stt'];
            taskTypes.forEach(function(tt) {
                var tr = document.createElement('tr');
                tr.innerHTML = '<td><strong>' + _esc(tt) + '</strong></td>';
                [routing, routingLight].forEach(function(rTable) {
                    var td = document.createElement('td');
                    (rTable[tt] || []).forEach(function(pn, i) {
                        var prov = providers[pn];
                        var pill = document.createElement('span');
                        pill.className = 'mdl-route-pill' +
                            (prov && prov.available ? ' available' : '') +
                            (prov && prov.on_cooldown ? ' cooldown' : '') +
                            (!prov ? ' missing' : '');
                        pill.textContent = (i + 1) + '. ' + pn;
                        td.appendChild(pill);
                    });
                    tr.appendChild(td);
                });
                tbody.appendChild(tr);
            });

            table.appendChild(tbody);
            rc.body.appendChild(table);
            routingEl.appendChild(rc.card);

        }).catch(function(e) {
            var cardsEl = document.getElementById('mdl-provider-cards');
            if (cardsEl) _error(cardsEl, e.message || 'Failed to load');
        });
    }

    function _firstHeavyModel(chains) {
        for (var tt in (chains || {})) {
            var list = chains[tt];
            if (list && list.length) return list[0];
        }
        return null;
    }

    function _countChainModels(chains) {
        var set = {};
        for (var tt in (chains || {})) {
            (chains[tt] || []).forEach(function(m) { set[m] = 1; });
        }
        return Object.keys(set).length;
    }

    function _runModelTest(providerName, model, resultEl, btn) {
        btn.disabled = true;
        btn.textContent = '...';
        resultEl.className = 'mdl-pcard-test-result';
        resultEl.textContent = '';
        NexusAPI.post('/api/models/test', { provider: providerName, model: model }).then(function(res) {
            btn.disabled = false;
            btn.textContent = 'Test';
            if (res.ok) {
                resultEl.className = 'mdl-pcard-test-result ok';
                resultEl.textContent = res.latency_ms + 'ms ok';
            } else {
                resultEl.className = 'mdl-pcard-test-result fail';
                resultEl.textContent = res.error ? res.error.slice(0, 60) : 'error';
                resultEl.title = res.error || '';
            }
        }).catch(function(e) {
            btn.disabled = false;
            btn.textContent = 'Test';
            resultEl.className = 'mdl-pcard-test-result fail';
            resultEl.textContent = e.message || 'error';
        });
    }

    function _runTestAll(btn) {
        btn.disabled = true;
        btn.textContent = 'Testing...';
        NexusAPI.get('/api/health-check').then(function(data) {
            btn.disabled = false;
            btn.textContent = 'Test All';
            var results = data.providers || {};
            var ok = 0, fail = 0;
            for (var n in results) {
                if (results[n].ok) ok++; else fail++;
            }
            _toast('Health check: ' + ok + ' ok, ' + fail + ' failed');
        }).catch(function(e) {
            btn.disabled = false;
            btn.textContent = 'Test All';
            _toast('Health check error: ' + (e.message || 'failed'));
        });
    }

    function _collectModels(chains, chainsLight) {
        var map = {};
        function addModels(chainsObj, suffix) {
            for (var tt in chainsObj) {
                (chainsObj[tt] || []).forEach(function(m) {
                    if (!map[m]) map[m] = { name: m, tasks: [] };
                    var label = tt + (suffix ? ' (L)' : '');
                    if (map[m].tasks.indexOf(label) < 0) map[m].tasks.push(label);
                });
            }
        }
        addModels(chains || {}, false);
        addModels(chainsLight || {}, true);
        return Object.values(map).sort(function(a, b) { return a.name.localeCompare(b.name); });
    }

    // ── Tab 2: Providers ──────────────────────────────────────────────────────

    function _renderProviders(panel) {
        _loading(panel);
        _loadConfig().then(function(data) {
            _configData = data;
            panel.innerHTML = '';

            var toolbar = document.createElement('div');
            toolbar.className = 'mdl-toolbar';
            toolbar.appendChild(_btn('Save All & Reload', 'crud-btn-submit', function() {
                _saveProviders(panel);
            }));
            toolbar.appendChild(_btn('Add Provider', 'crud-btn-submit mdl-btn-outline', function() {
                _showAddProviderModal(panel);
            }));
            panel.appendChild(toolbar);

            var parsed = data.parsed || {};
            var providers = parsed.providers || {};

            Object.keys(providers).forEach(function(name) {
                var pconf = providers[name];
                var acc = _createProviderAccordion(name, pconf, parsed.model_metadata || {});
                panel.appendChild(acc);
            });
        }).catch(function(e) {
            _error(panel, e.message);
        });
    }

    function _createProviderAccordion(name, pconf, metadata) {
        var wrap = document.createElement('div');
        wrap.className = 'mdl-accordion';
        wrap.dataset.provider = name;

        // Header
        var header = document.createElement('div');
        header.className = 'mdl-accordion-header';
        var modelCount = _countModels(pconf.models || {});
        header.innerHTML = '<span class="mdl-accordion-arrow">&#9654;</span>' +
            '<strong>' + _esc(name) + '</strong>' +
            '<span class="mdl-badge mdl-badge-dim">' + _esc(pconf.type || '?') + '</span>' +
            '<span class="mdl-badge mdl-badge-dim">' + modelCount + ' models</span>';
        header.addEventListener('click', function() {
            wrap.classList.toggle('open');
        });
        wrap.appendChild(header);

        // Body
        var body = document.createElement('div');
        body.className = 'mdl-accordion-body';

        // Info fields
        var fields = [
            { label: 'Base URL', key: 'base_url', type: 'text' },
            { label: 'API Key Env', key: 'api_key_env', type: 'readonly' },
        ];
        fields.forEach(function(f) {
            var row = _formRow(f.label, f.key, pconf[f.key] || '', f.type, name);
            body.appendChild(row);
        });

        // Toggles
        var toggleRow = document.createElement('div');
        toggleRow.className = 'mdl-form-row';
        toggleRow.innerHTML = '<label>Supports</label>';
        var togglesWrap = document.createElement('div');
        togglesWrap.className = 'mdl-toggles';

        ['supports_streaming', 'supports_tools'].forEach(function(key) {
            var tLabel = document.createElement('label');
            tLabel.className = 'mdl-toggle-label';
            var cb = document.createElement('input');
            cb.type = 'checkbox';
            cb.checked = !!pconf[key];
            cb.dataset.provider = name;
            cb.dataset.field = key;
            cb.addEventListener('change', function() { _dirty = true; });
            tLabel.appendChild(cb);
            tLabel.appendChild(document.createTextNode(' ' + key.replace('supports_', '')));
            togglesWrap.appendChild(tLabel);
        });
        toggleRow.appendChild(togglesWrap);
        body.appendChild(toggleRow);

        // Limits
        var limits = pconf.limits || {};
        if (Object.keys(limits).length) {
            var limitsDiv = document.createElement('div');
            limitsDiv.className = 'mdl-form-section';
            limitsDiv.innerHTML = '<div class="mdl-form-section-title">Limits</div>';
            Object.keys(limits).forEach(function(k) {
                limitsDiv.appendChild(_formRow(k, 'limits.' + k, limits[k], 'number', name));
            });
            body.appendChild(limitsDiv);
        }

        // Model Chains
        var models = pconf.models || {};
        var chainsDiv = document.createElement('div');
        chainsDiv.className = 'mdl-form-section';
        chainsDiv.innerHTML = '<div class="mdl-form-section-title">Model Chains</div>';

        Object.keys(models).forEach(function(taskType) {
            var variants = models[taskType] || {};
            var taskDiv = document.createElement('div');
            taskDiv.className = 'mdl-chain-group';
            taskDiv.innerHTML = '<div class="mdl-chain-task">' + _esc(taskType) + '</div>';

            ['heavy', 'light'].forEach(function(variant) {
                var modelList = variants[variant] || [];
                var vDiv = document.createElement('div');
                vDiv.className = 'mdl-chain-variant';
                vDiv.innerHTML = '<span class="mdl-chain-variant-label">' + variant + ':</span>';

                var listEl = document.createElement('div');
                listEl.className = 'mdl-chain-list';
                listEl.dataset.provider = name;
                listEl.dataset.task = taskType;
                listEl.dataset.variant = variant;
                listEl.addEventListener('dragover', function(e) { e.preventDefault(); });
                listEl.addEventListener('drop', function(e) { e.preventDefault(); });

                modelList.forEach(function(m, idx) {
                    listEl.appendChild(_createChainItem(m, name, taskType, variant, idx, metadata));
                });

                // Add model input
                var addRow = document.createElement('div');
                addRow.className = 'mdl-chain-add';
                var addInput = document.createElement('input');
                addInput.type = 'text';
                addInput.className = 'mdl-chain-input';
                addInput.placeholder = 'model name...';
                var addBtn = _btn('+', 'mdl-chain-add-btn', function() {
                    var val = addInput.value.trim();
                    if (!val) return;
                    var newItem = _createChainItem(val, name, taskType, variant, listEl.children.length, metadata);
                    listEl.appendChild(newItem);
                    addInput.value = '';
                    _dirty = true;
                });
                addRow.appendChild(addInput);
                addRow.appendChild(addBtn);

                vDiv.appendChild(listEl);
                vDiv.appendChild(addRow);
                taskDiv.appendChild(vDiv);
            });

            chainsDiv.appendChild(taskDiv);
        });

        body.appendChild(chainsDiv);

        // Delete provider button
        var delBtn = _btn('Delete Provider', 'mdl-btn-danger', function() {
            if (!confirm('Delete provider "' + name + '"?')) return;
            wrap.remove();
            _dirty = true;
        });
        body.appendChild(delBtn);

        wrap.appendChild(body);
        return wrap;
    }

    function _createChainItem(modelName, provider, taskType, variant, idx, metadata) {
        var item = document.createElement('div');
        item.className = 'mdl-chain-item';
        item.draggable = true;
        item.dataset.model = modelName;

        var grip = document.createElement('span');
        grip.className = 'mdl-chain-grip';
        grip.textContent = '\u2261';
        item.appendChild(grip);

        var nameEl = document.createElement('span');
        nameEl.className = 'mdl-chain-name';
        nameEl.textContent = modelName;
        item.appendChild(nameEl);

        var meta = (metadata || {})[modelName];
        if (meta && meta.tier) item.appendChild(_tierBadge(meta.tier));

        var removeBtn = document.createElement('button');
        removeBtn.className = 'mdl-chain-remove';
        removeBtn.textContent = '\u00d7';
        removeBtn.addEventListener('click', function() {
            item.remove();
            _dirty = true;
        });
        item.appendChild(removeBtn);

        // Drag-and-drop within same list
        item.addEventListener('dragstart', function(e) {
            e.dataTransfer.setData('text/plain', idx);
            item.classList.add('dragging');
        });
        item.addEventListener('dragend', function() {
            item.classList.remove('dragging');
        });
        item.addEventListener('dragover', function(e) {
            e.preventDefault();
            var list = item.parentNode;
            var dragging = list.querySelector('.dragging');
            if (dragging && dragging !== item) {
                var rect = item.getBoundingClientRect();
                var midY = rect.top + rect.height / 2;
                if (e.clientY < midY) {
                    list.insertBefore(dragging, item);
                } else {
                    list.insertBefore(dragging, item.nextSibling);
                }
                _dirty = true;
            }
        });

        return item;
    }

    function _formRow(label, key, value, type, provider) {
        var row = document.createElement('div');
        row.className = 'mdl-form-row';
        row.innerHTML = '<label>' + _esc(label) + '</label>';
        if (type === 'readonly') {
            var span = document.createElement('span');
            span.className = 'mdl-form-value';
            span.textContent = value;
            row.appendChild(span);
        } else {
            var input = document.createElement('input');
            input.type = type || 'text';
            input.className = 'crud-input';
            input.value = value;
            input.dataset.provider = provider;
            input.dataset.field = key;
            input.addEventListener('input', function() { _dirty = true; });
            row.appendChild(input);
        }
        return row;
    }

    function _countModels(modelsDict) {
        var set = {};
        for (var tt in modelsDict) {
            var variants = modelsDict[tt] || {};
            for (var v in variants) {
                (variants[v] || []).forEach(function(m) { set[m] = 1; });
            }
        }
        return Object.keys(set).length;
    }

    function _saveProviders(panel) {
        // Collect config from DOM
        var config = JSON.parse(JSON.stringify(_configData.parsed));

        // Rebuild providers from accordion elements
        var newProviders = {};
        panel.querySelectorAll('.mdl-accordion').forEach(function(acc) {
            var name = acc.dataset.provider;
            var orig = config.providers[name] || {};
            var updated = JSON.parse(JSON.stringify(orig));

            // Text inputs
            acc.querySelectorAll('input[data-field]').forEach(function(input) {
                var field = input.dataset.field;
                if (input.type === 'checkbox') {
                    updated[field] = input.checked;
                } else if (field.startsWith('limits.')) {
                    var limKey = field.replace('limits.', '');
                    if (!updated.limits) updated.limits = {};
                    updated.limits[limKey] = input.type === 'number' ? Number(input.value) : input.value;
                } else {
                    updated[field] = input.value;
                }
            });

            // Model chains from DOM
            var models = {};
            acc.querySelectorAll('.mdl-chain-list').forEach(function(list) {
                var task = list.dataset.task;
                var variant = list.dataset.variant;
                if (!models[task]) models[task] = {};
                var items = [];
                list.querySelectorAll('.mdl-chain-item').forEach(function(item) {
                    items.push(item.dataset.model);
                });
                models[task][variant] = items;
            });
            if (Object.keys(models).length) updated.models = models;

            newProviders[name] = updated;
        });

        config.providers = newProviders;

        _saveConfig(config).then(function(res) {
            _dirty = false;
            _toast('Config saved! Providers: ' + (res.providers || []).join(', '));
            _configData = null;
            _switchTab('overview');
        }).catch(function(e) {
            var detail = e.message || 'Save failed';
            if (e.detail && e.detail.errors) detail = e.detail.errors.join('; ');
            _toast('Error: ' + detail);
        });
    }

    function _showAddProviderModal(panel) {
        var overlay = document.createElement('div');
        overlay.className = 'mdl-modal-overlay';
        var modal = document.createElement('div');
        modal.className = 'mdl-modal';
        modal.innerHTML =
            '<h3>Add Provider</h3>' +
            '<div class="mdl-form-row"><label>Name</label><input type="text" class="crud-input" id="mdl-new-name" placeholder="my_provider"></div>' +
            '<div class="mdl-form-row"><label>Type</label><select class="crud-input" id="mdl-new-type"><option>openai_compatible</option><option>gemini</option><option>anthropic</option></select></div>' +
            '<div class="mdl-form-row"><label>Base URL</label><input type="text" class="crud-input" id="mdl-new-url" placeholder="https://api.example.com/v1"></div>' +
            '<div class="mdl-form-row"><label>API Key Env</label><input type="text" class="crud-input" id="mdl-new-key" placeholder="MY_API_KEY"></div>' +
            '<div class="mdl-modal-actions"></div>';

        var actions = modal.querySelector('.mdl-modal-actions');
        actions.appendChild(_btn('Cancel', 'crud-btn-submit mdl-btn-outline', function() {
            overlay.remove();
        }));
        actions.appendChild(_btn('Add', 'crud-btn-submit', function() {
            var name = document.getElementById('mdl-new-name').value.trim();
            if (!name) return;

            var newConf = {
                type: document.getElementById('mdl-new-type').value,
                base_url: document.getElementById('mdl-new-url').value.trim(),
                api_key_env: document.getElementById('mdl-new-key').value.trim(),
                supports_streaming: true,
                supports_tools: true,
                limits: {},
                quirks: [],
                extra_body: {},
                extra_headers: {},
                models: { chat: { heavy: [], light: [] } }
            };

            var acc = _createProviderAccordion(name, newConf, (_configData && _configData.parsed) ? _configData.parsed.model_metadata : {});
            acc.classList.add('open');
            panel.appendChild(acc);
            _dirty = true;
            overlay.remove();
        }));

        overlay.appendChild(modal);
        overlay.addEventListener('click', function(e) { if (e.target === overlay) overlay.remove(); });
        document.body.appendChild(overlay);
    }

    // ── Tab 3: Routing ────────────────────────────────────────────────────────

    function _renderRouting(panel) {
        _loading(panel);
        _loadConfig().then(function(data) {
            _configData = data;
            panel.innerHTML = '';

            var toolbar = document.createElement('div');
            toolbar.className = 'mdl-toolbar';
            toolbar.appendChild(_btn('Save & Reload', 'crud-btn-submit', function() {
                _saveRouting(panel);
            }));
            toolbar.appendChild(_btn('Reset', 'crud-btn-submit mdl-btn-outline', function() {
                _configData = null;
                _dirty = false;
                _renderRouting(panel);
            }));
            panel.appendChild(toolbar);

            var parsed = data.parsed || {};
            var routing = parsed.routing || {};
            var providerNames = Object.keys(parsed.providers || {});
            var taskTypes = ['chat', 'coding', 'reasoning', 'vision', 'stt'];

            taskTypes.forEach(function(tt) {
                var variants = routing[tt] || {};
                var card = _createCard(tt.charAt(0).toUpperCase() + tt.slice(1));
                card.card.className += ' mdl-routing-card';

                var wrap = document.createElement('div');
                wrap.className = 'mdl-routing-variants';

                ['heavy', 'light'].forEach(function(variant) {
                    var col = document.createElement('div');
                    col.className = 'mdl-routing-col';
                    col.innerHTML = '<div class="mdl-routing-col-title">' + variant.toUpperCase() + '</div>';

                    var list = document.createElement('div');
                    list.className = 'mdl-routing-list';
                    list.dataset.task = tt;
                    list.dataset.variant = variant;

                    var pnames = variants[variant] || [];
                    pnames.forEach(function(pn, idx) {
                        list.appendChild(_createRoutePill(pn, idx));
                    });

                    // Drop zone
                    list.addEventListener('dragover', function(e) { e.preventDefault(); });
                    list.addEventListener('drop', function(e) { e.preventDefault(); });

                    col.appendChild(list);

                    // Add dropdown
                    var addRow = document.createElement('div');
                    addRow.className = 'mdl-routing-add';
                    var select = document.createElement('select');
                    select.className = 'crud-input mdl-routing-select';
                    var defaultOpt = document.createElement('option');
                    defaultOpt.value = '';
                    defaultOpt.textContent = '+ add provider';
                    select.appendChild(defaultOpt);
                    providerNames.forEach(function(pn) {
                        var opt = document.createElement('option');
                        opt.value = pn;
                        opt.textContent = pn;
                        select.appendChild(opt);
                    });
                    select.addEventListener('change', function() {
                        var val = select.value;
                        if (!val) return;
                        list.appendChild(_createRoutePill(val, list.children.length));
                        select.value = '';
                        _dirty = true;
                    });
                    addRow.appendChild(select);
                    col.appendChild(addRow);

                    wrap.appendChild(col);
                });

                card.body.appendChild(wrap);
                panel.appendChild(card.card);
            });
        }).catch(function(e) {
            _error(panel, e.message);
        });
    }

    function _createRoutePill(name, idx) {
        var pill = document.createElement('div');
        pill.className = 'mdl-route-item';
        pill.draggable = true;
        pill.dataset.provider = name;

        var num = document.createElement('span');
        num.className = 'mdl-route-num';
        num.textContent = (idx + 1);
        pill.appendChild(num);

        var grip = document.createElement('span');
        grip.className = 'mdl-chain-grip';
        grip.textContent = '\u2261';
        pill.appendChild(grip);

        var label = document.createElement('span');
        label.textContent = name;
        pill.appendChild(label);

        var removeBtn = document.createElement('button');
        removeBtn.className = 'mdl-chain-remove';
        removeBtn.textContent = '\u00d7';
        removeBtn.addEventListener('click', function() {
            pill.remove();
            _dirty = true;
            _renumberRouteList(pill.parentNode);
        });
        pill.appendChild(removeBtn);

        // Drag-and-drop
        pill.addEventListener('dragstart', function(e) {
            e.dataTransfer.setData('text/plain', '');
            pill.classList.add('dragging');
        });
        pill.addEventListener('dragend', function() {
            pill.classList.remove('dragging');
            _renumberRouteList(pill.parentNode);
        });
        pill.addEventListener('dragover', function(e) {
            e.preventDefault();
            var list = pill.parentNode;
            var dragging = list.querySelector('.dragging');
            if (dragging && dragging !== pill) {
                var rect = pill.getBoundingClientRect();
                var midY = rect.top + rect.height / 2;
                if (e.clientY < midY) {
                    list.insertBefore(dragging, pill);
                } else {
                    list.insertBefore(dragging, pill.nextSibling);
                }
                _dirty = true;
            }
        });

        return pill;
    }

    function _renumberRouteList(list) {
        if (!list) return;
        list.querySelectorAll('.mdl-route-item').forEach(function(item, i) {
            var num = item.querySelector('.mdl-route-num');
            if (num) num.textContent = (i + 1);
        });
    }

    function _saveRouting(panel) {
        var config = JSON.parse(JSON.stringify(_configData.parsed));
        var routing = {};

        panel.querySelectorAll('.mdl-routing-list').forEach(function(list) {
            var task = list.dataset.task;
            var variant = list.dataset.variant;
            if (!routing[task]) routing[task] = {};
            var items = [];
            list.querySelectorAll('.mdl-route-item').forEach(function(item) {
                items.push(item.dataset.provider);
            });
            routing[task][variant] = items;
        });

        config.routing = routing;

        _saveConfig(config).then(function(res) {
            _dirty = false;
            _toast('Routing saved! Providers: ' + (res.providers || []).join(', '));
            _configData = null;
            _switchTab('overview');
        }).catch(function(e) {
            var detail = e.message || 'Save failed';
            if (e.detail && e.detail.errors) detail = e.detail.errors.join('; ');
            _toast('Error: ' + detail);
        });
    }

    // ── Tab 4: YAML ───────────────────────────────────────────────────────────

    function _renderYaml(panel) {
        _loading(panel);
        _loadConfig().then(function(data) {
            _configData = data;
            panel.innerHTML = '';

            var toolbar = document.createElement('div');
            toolbar.className = 'mdl-toolbar';

            var statusEl = document.createElement('span');
            statusEl.className = 'mdl-yaml-status';
            statusEl.id = 'mdl-yaml-status';

            toolbar.appendChild(_btn('Validate', 'crud-btn-submit mdl-btn-outline', function() {
                _doValidate(textarea.value, statusEl);
            }));
            toolbar.appendChild(_btn('Save & Reload', 'crud-btn-submit', function() {
                _doSaveYaml(textarea.value, statusEl);
            }));
            toolbar.appendChild(_btn('Download Backup', 'crud-btn-submit mdl-btn-outline', function() {
                var blob = new Blob([data.raw], { type: 'text/yaml' });
                var a = document.createElement('a');
                a.href = URL.createObjectURL(blob);
                a.download = 'models_backup_' + new Date().toISOString().slice(0, 10) + '.yaml';
                a.click();
            }));
            toolbar.appendChild(statusEl);
            panel.appendChild(toolbar);

            // Editor
            var editorWrap = document.createElement('div');
            editorWrap.className = 'mdl-yaml-wrap';

            var lineNums = document.createElement('div');
            lineNums.className = 'mdl-yaml-lines';
            lineNums.id = 'mdl-yaml-lines';

            var editorContainer = document.createElement('div');
            editorContainer.className = 'mdl-yaml-editor';

            var pre = document.createElement('pre');
            pre.className = 'mdl-yaml-highlight';
            var code = document.createElement('code');
            code.className = 'language-yaml';
            code.id = 'mdl-yaml-code';
            pre.appendChild(code);

            var textarea = document.createElement('textarea');
            textarea.className = 'mdl-yaml-textarea';
            textarea.id = 'mdl-yaml-input';
            textarea.spellcheck = false;
            textarea.value = data.raw || '';

            editorContainer.appendChild(pre);
            editorContainer.appendChild(textarea);
            editorWrap.appendChild(lineNums);
            editorWrap.appendChild(editorContainer);
            panel.appendChild(editorWrap);

            // Error display
            var errorBox = document.createElement('div');
            errorBox.className = 'mdl-yaml-errors hidden';
            errorBox.id = 'mdl-yaml-errors';
            panel.appendChild(errorBox);

            // Initialize highlighting
            _updateHighlight(textarea, code, lineNums);

            textarea.addEventListener('input', function() {
                _dirty = true;
                _updateHighlight(textarea, code, lineNums);
            });

            // Sync scroll
            textarea.addEventListener('scroll', function() {
                pre.scrollTop = textarea.scrollTop;
                pre.scrollLeft = textarea.scrollLeft;
                lineNums.scrollTop = textarea.scrollTop;
            });

            // Tab key inserts spaces
            textarea.addEventListener('keydown', function(e) {
                if (e.key === 'Tab') {
                    e.preventDefault();
                    var start = textarea.selectionStart;
                    var end = textarea.selectionEnd;
                    textarea.value = textarea.value.substring(0, start) + '  ' + textarea.value.substring(end);
                    textarea.selectionStart = textarea.selectionEnd = start + 2;
                    _updateHighlight(textarea, code, lineNums);
                    _dirty = true;
                }
                if ((e.ctrlKey || e.metaKey) && e.key === 's') {
                    e.preventDefault();
                    _doSaveYaml(textarea.value, statusEl);
                }
            });

        }).catch(function(e) {
            _error(panel, e.message);
        });
    }

    function _updateHighlight(textarea, code, lineNums) {
        var text = textarea.value;
        code.textContent = text;
        if (window.hljs) {
            hljs.highlightElement(code);
        }

        // Line numbers
        var lines = text.split('\n');
        var nums = '';
        for (var i = 1; i <= lines.length; i++) {
            nums += i + '\n';
        }
        lineNums.textContent = nums;
    }

    function _doValidate(yamlStr, statusEl) {
        statusEl.className = 'mdl-yaml-status';
        statusEl.textContent = 'Validating...';
        var errorBox = document.getElementById('mdl-yaml-errors');

        _validateYaml(yamlStr).then(function(res) {
            if (res.valid) {
                statusEl.className = 'mdl-yaml-status valid';
                statusEl.textContent = 'Valid';
                errorBox.classList.add('hidden');
                errorBox.innerHTML = '';
            } else {
                statusEl.className = 'mdl-yaml-status invalid';
                statusEl.textContent = res.errors.length + ' error(s)';
                errorBox.classList.remove('hidden');
                errorBox.innerHTML = '<strong>Errors:</strong><ul>' +
                    res.errors.map(function(e) { return '<li>' + _esc(e) + '</li>'; }).join('') +
                    '</ul>';
            }
        }).catch(function(e) {
            statusEl.className = 'mdl-yaml-status invalid';
            statusEl.textContent = 'Validation failed';
        });
    }

    function _doSaveYaml(yamlStr, statusEl) {
        statusEl.className = 'mdl-yaml-status';
        statusEl.textContent = 'Saving...';
        var errorBox = document.getElementById('mdl-yaml-errors');

        _saveYaml(yamlStr).then(function(res) {
            _dirty = false;
            statusEl.className = 'mdl-yaml-status valid';
            statusEl.textContent = 'Saved!';
            errorBox.classList.add('hidden');
            _toast('Config saved! Providers: ' + (res.providers || []).join(', '));
            _configData = null;
            setTimeout(function() { _switchTab('overview'); }, 800);
        }).catch(function(e) {
            statusEl.className = 'mdl-yaml-status invalid';
            var detail = e.message || 'Save failed';
            if (e.detail && e.detail.errors) {
                detail = e.detail.errors.join('; ');
                errorBox.classList.remove('hidden');
                errorBox.innerHTML = '<strong>Errors:</strong><ul>' +
                    e.detail.errors.map(function(err) { return '<li>' + _esc(err) + '</li>'; }).join('') +
                    '</ul>';
            }
            statusEl.textContent = 'Error: ' + detail;
        });
    }

    return { render: render };
})();
