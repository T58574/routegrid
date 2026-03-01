window.NexusMarketplace = (function() {

    function _escHtml(str) {
        if (!str) return '';
        return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function _humanizeError(msg) {
        if (!msg) return 'причина неизвестна';
        if (msg.indexOf('Errno 9') !== -1 || msg.indexOf('Bad file descriptor') !== -1)
            return 'Процесс сервера завершился неожиданно. Проверьте наличие node/npx/uvx в PATH.';
        if (msg.indexOf('FileNotFoundError') !== -1 || msg.indexOf('No such file') !== -1 || msg.indexOf('cannot find the file') !== -1)
            return 'Команда запуска не найдена. Установите node или uvx.';
        if (msg.indexOf('timed out') !== -1 || msg.indexOf('TimeoutError') !== -1)
            return 'Сервер не ответил за 30 секунд.';
        if (msg.indexOf('Connection refused') !== -1)
            return 'Сервер отклонил подключение. Проверьте URL.';
        return msg;
    }

    var _debounceTimer = null;

    function _showLoading(el) {
        el.innerHTML = '<div class="loading"><span class="loading-spinner"></span></div>';
    }

    function _badgeHtml(text, extraClass) {
        return '<span class="badge' + (extraClass ? ' ' + extraClass : '') + '">' + _escHtml(text) + '</span>';
    }

    function _showEnvModal(pkg, onSubmit) {
        var overlay = document.createElement('div');
        overlay.className = 'modal-overlay';

        var modal = document.createElement('div');
        modal.className = 'modal-card';

        var title = document.createElement('h3');
        title.textContent = 'Настройка ' + pkg.name;
        title.style.marginBottom = '12px';
        modal.appendChild(title);

        var desc = document.createElement('p');
        desc.style.cssText = 'font-size:0.85rem;color:var(--text-muted);margin-bottom:16px';
        desc.textContent = 'Заполните API ключи для подключения сервера. Пустые значения можно дописать позже в .env файле.';
        modal.appendChild(desc);

        var inputs = {};
        pkg.env_vars.forEach(function(envVar) {
            var label = document.createElement('label');
            label.style.cssText = 'display:block;margin-bottom:12px';

            var labelText = document.createElement('span');
            labelText.style.cssText = 'display:block;font-size:0.82rem;color:var(--text-secondary);margin-bottom:4px';
            labelText.textContent = envVar;
            label.appendChild(labelText);

            var input = document.createElement('input');
            input.className = 'crud-input';
            input.placeholder = envVar;
            input.style.width = '100%';

            label.appendChild(input);
            modal.appendChild(label);
            inputs[envVar] = input;
        });

        var btnRow = document.createElement('div');
        btnRow.style.cssText = 'display:flex;gap:8px;margin-top:16px;justify-content:flex-end';

        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'crud-btn-cancel';
        cancelBtn.textContent = 'Отмена';
        cancelBtn.onclick = function() { document.body.removeChild(overlay); };

        var submitBtn = document.createElement('button');
        submitBtn.className = 'crud-btn-submit';
        submitBtn.textContent = 'Установить';
        submitBtn.onclick = function() {
            var envValues = {};
            Object.keys(inputs).forEach(function(key) { envValues[key] = inputs[key].value; });
            document.body.removeChild(overlay);
            onSubmit(envValues);
        };

        btnRow.appendChild(cancelBtn);
        btnRow.appendChild(submitBtn);
        modal.appendChild(btnRow);
        overlay.appendChild(modal);
        document.body.appendChild(overlay);

        overlay.addEventListener('click', function(e) {
            if (e.target === overlay) document.body.removeChild(overlay);
        });
    }

    function _makeInstallBtn(pkg, card) {
        var btn = document.createElement('button');
        btn.className = 'mp-btn-install crud-btn-submit';
        btn.textContent = 'Установить';
        btn.onclick = function() {
            if (pkg.env_vars && pkg.env_vars.length > 0) {
                _showEnvModal(pkg, function(envValues) { _doInstall(pkg, envValues, btn, card); });
            } else {
                _doInstall(pkg, {}, btn, card);
            }
        };
        return btn;
    }

    function _makeUninstallBtn(pkg, card) {
        var btn = document.createElement('button');
        btn.className = 'mp-btn-uninstall';
        btn.textContent = 'Удалить';
        btn.onclick = function() { _doUninstall(pkg, btn, card); };
        return btn;
    }

    function _clearStatus(card) {
        var el = card.querySelector('.mp-status');
        if (el) el.remove();
        var el2 = card.querySelector('.mp-error');
        if (el2) el2.remove();
    }

    function _showStatus(card, html, isError) {
        _clearStatus(card);
        var el = document.createElement('div');
        el.className = isError ? 'mp-error' : 'mp-status';
        el.innerHTML = html;
        var footer = card.querySelector('.mp-card-footer');
        if (footer) footer.parentNode.insertBefore(el, footer);
    }

    async function _doInstall(pkg, envValues, btn, card) {
        btn.disabled = true;
        btn.textContent = 'Подключаю...';
        _clearStatus(card);
        _showStatus(card, '<span class="loading-spinner" style="width:14px;height:14px;display:inline-block;vertical-align:middle;margin-right:6px"></span>Скачиваю и подключаю сервер...');
        try {
            var resp = await NexusAPI.post('/api/marketplace/install', { package_info: pkg, env_values: envValues });
            if (resp.name) pkg.server_name = resp.name;
            btn.replaceWith(_makeUninstallBtn(pkg, card));

            // Show result
            var tools = resp.tools || [];
            if (resp.connected && tools.length > 0) {
                var toolNames = tools.slice(0, 5).map(function(t) {
                    return t.description || t.name;
                });
                var msg = '<span class="mp-status-icon">✓</span> Подключено — <b>' + tools.length + '</b> инструмент' + _plural(tools.length) + ':';
                msg += '<ul class="mp-tool-list">';
                toolNames.forEach(function(n) { msg += '<li>' + _escHtml(n) + '</li>'; });
                if (tools.length > 5) msg += '<li>...и ещё ' + (tools.length - 5) + '</li>';
                msg += '</ul>';
                _showStatus(card, msg);
            } else if (resp.connected) {
                _showStatus(card, '<span class="mp-status-icon">✓</span> Сервер подключён');
            } else {
                var errMsg = _humanizeError(resp.error);
                var serverName = resp.name || pkg.server_name;
                var logsHref = serverName ? ('/api/mcp/servers/' + encodeURIComponent(serverName) + '/logs') : '';
                var logsLink = logsHref ? ' <a href="' + logsHref + '" target="_blank" style="color:#a78bfa;font-size:0.75rem">stderr лог →</a>' : '';
                _showStatus(card, '<span class="mp-status-icon mp-warn">⚠</span> Конфиг сохранён, но подключение не удалось:<br>' +
                    '<span style="color:var(--text-muted);font-size:0.78rem">' + _escHtml(errMsg) + logsLink + '</span>' +
                    '<div style="margin-top:8px"><button class="mp-btn-retry crud-btn-cancel" style="font-size:0.78rem;padding:3px 10px">↻ Попробовать снова</button></div>');
                var retryBtn = card.querySelector('.mp-btn-retry');
                if (retryBtn) {
                    retryBtn.onclick = function() {
                        if (serverName) {
                            retryBtn.disabled = true;
                            retryBtn.textContent = 'Подключаю...';
                            NexusAPI.post('/api/mcp/servers/' + encodeURIComponent(serverName) + '/reload')
                                .then(function() { _clearStatus(card); _showStatus(card, '<span class="mp-status-icon">✓</span> Подключено'); })
                                .catch(function(e) { _showStatus(card, '<span class="mp-status-icon mp-warn">⚠</span> ' + _escHtml(_humanizeError(e.message || String(e))), true); });
                        }
                    };
                }
            }
        } catch(e) {
            btn.disabled = false;
            btn.textContent = 'Установить';
            _showStatus(card, 'Ошибка: ' + _escHtml(e.message || String(e)), true);
        }
    }

    function _plural(n) {
        var mod = n % 10;
        var mod100 = n % 100;
        if (mod === 1 && mod100 !== 11) return '';
        if (mod >= 2 && mod <= 4 && (mod100 < 12 || mod100 > 14)) return 'а';
        return 'ов';
    }

    async function _doUninstall(pkg, btn, card) {
        btn.disabled = true;
        btn.textContent = 'Удаляю...';
        _clearStatus(card);
        try {
            await NexusAPI.post('/api/marketplace/uninstall/' + encodeURIComponent(pkg.server_name || pkg.name), {});
            btn.replaceWith(_makeInstallBtn(pkg, card));
            _showStatus(card, '<span class="mp-status-icon">✓</span> Сервер отключён и удалён');
            setTimeout(function() { _clearStatus(card); }, 3000);
        } catch(e) {
            btn.disabled = false;
            btn.textContent = 'Удалить';
            _showStatus(card, 'Ошибка: ' + _escHtml(e.message || String(e)), true);
        }
    }

    function _renderCard(pkg, installed) {
        var card = document.createElement('div');
        card.className = 'card mp-card';

        var header = document.createElement('div');
        header.className = 'card-header';

        var h3 = document.createElement('h3');
        h3.textContent = pkg.name;

        var badges = document.createElement('div');
        badges.className = 'mp-badges';
        badges.innerHTML = _badgeHtml(pkg.registry_type) + _badgeHtml(pkg.transport);
        if (pkg.source && pkg.source !== 'featured') {
            badges.innerHTML += _badgeHtml(pkg.source, 'mp-source');
        }
        if (pkg.env_vars && pkg.env_vars.length > 0) {
            badges.innerHTML += _badgeHtml('API key', 'mp-env-badge');
        }

        header.appendChild(h3);
        header.appendChild(badges);
        card.appendChild(header);

        var body = document.createElement('div');
        body.className = 'card-body';

        var desc = document.createElement('p');
        desc.className = 'mp-desc';
        desc.textContent = pkg.description || '';
        body.appendChild(desc);

        var footer = document.createElement('div');
        footer.className = 'mp-card-footer';

        if (pkg.repo_url) {
            var link = document.createElement('a');
            link.href = pkg.repo_url;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.textContent = 'GitHub';
            link.style.cssText = 'font-size:0.85rem';
            footer.appendChild(link);
        }

        if (installed) {
            footer.appendChild(_makeUninstallBtn(pkg, card));
        } else {
            footer.appendChild(_makeInstallBtn(pkg, card));
        }

        body.appendChild(footer);
        card.appendChild(body);
        return card;
    }

    function _renderFeatured(data, resultsEl) {
        var featured = data.featured || {};
        var installedSet = new Set(data.installed || []);
        resultsEl.innerHTML = '';

        var categories = Object.keys(featured);
        if (!categories.length) {
            resultsEl.innerHTML = '<div class="text-muted" style="padding:20px">Каталог пуст</div>';
            return;
        }

        categories.forEach(function(cat) {
            var section = document.createElement('div');
            section.className = 'mp-category';

            var catTitle = document.createElement('h3');
            catTitle.className = 'mp-category-title';
            catTitle.textContent = cat;
            section.appendChild(catTitle);

            var grid = document.createElement('div');
            grid.className = 'cards-grid';

            featured[cat].forEach(function(pkg) {
                grid.appendChild(_renderCard(pkg, installedSet.has(pkg.server_name)));
            });

            section.appendChild(grid);
            resultsEl.appendChild(section);
        });
    }

    function _renderSearchResults(data, resultsEl) {
        var results = data.results || [];
        var installedSet = new Set(data.installed || []);
        resultsEl.innerHTML = '';

        if (!results.length) {
            resultsEl.innerHTML = '<div class="text-muted" style="padding:20px">Ничего не найдено</div>';
            return;
        }

        var grid = document.createElement('div');
        grid.className = 'cards-grid';
        results.forEach(function(pkg) {
            grid.appendChild(_renderCard(pkg, installedSet.has(pkg.server_name)));
        });
        resultsEl.appendChild(grid);
    }

    async function _loadFeatured(resultsEl) {
        _showLoading(resultsEl);
        try {
            var data = await NexusAPI.get('/api/marketplace/search?limit=20');
            _renderFeatured(data, resultsEl);
        } catch(e) {
            resultsEl.innerHTML = '<div class="error-msg">Ошибка: ' + _escHtml(e.message || String(e)) + '</div>';
        }
    }

    async function _search(query, resultsEl) {
        _showLoading(resultsEl);
        try {
            var data = await NexusAPI.get('/api/marketplace/search?limit=20&q=' + encodeURIComponent(query));
            _renderSearchResults(data, resultsEl);
        } catch(e) {
            resultsEl.innerHTML = '<div class="error-msg">Ошибка: ' + _escHtml(e.message || String(e)) + '</div>';
        }
    }

    var _catalogs = [
        {
            name: 'Anthropic Registry',
            icon: '🔒',
            trust: 'verified',
            trustLabel: 'Верифицирован',
            url: 'https://registry.modelcontextprotocol.io',
            desc: 'Официальный реестр от Anthropic. Только проверенные серверы от реальных компаний — Notion, Slack, Figma, Atlassian, Linear и другие. Если нужный сервис есть тут — бери отсюда и не думай.',
            tip: 'Первая остановка. Всё проверено.'
        },
        {
            name: 'awesome-mcp-servers',
            icon: '📚',
            trust: 'curated',
            trustLabel: 'Курируемый',
            url: 'https://github.com/punkpeye/awesome-mcp-servers',
            desc: 'Курируемый GitHub-список от сообщества. Серверы разбиты по категориям: базы данных, DevOps, аналитика, файлы и т.д. Отбор строже чем в автоматических каталогах, но «курируемый» ≠ «безопасный».',
            tip: 'Хорошая точка входа для поиска под задачу.'
        },
        {
            name: 'Smithery',
            icon: '🔧',
            trust: 'mixed',
            trustLabel: 'Удобный',
            url: 'https://smithery.ai',
            desc: 'Каталог с удобной установкой через CLI одной командой. Тысячи серверов, можно запускать на их стороне. Были вопросы про безопасность CLI — код долго был закрыт.',
            tip: 'Для экспериментов — ок. Для прода — подумай.'
        },
        {
            name: 'PulseMCP',
            icon: '📊',
            trust: 'mixed',
            trustLabel: 'Аналитика',
            url: 'https://pulsemcp.com',
            desc: 'Каталог + аналитика + email-рассылка. Показывает какие серверы набирают популярность, статистику скачиваний. Фильтрации по качеству нет.',
            tip: 'Следить за трендами и новинками.'
        },
        {
            name: 'mcp.so',
            icon: '🌐',
            trust: 'unverified',
            trustLabel: 'Без проверки',
            url: 'https://mcp.so',
            desc: 'Самый большой каталог по количеству. Тысячи серверов, есть фильтр «Featured» от редакции. Большинство серверов никто не проверял — Featured единственный способ отсеять мусор.',
            tip: 'Большой выбор, но смотри Featured.'
        }
    ];

    function _renderCatalogs() {
        var html = '<div class="mp-catalogs">';
        html += '<h3 class="mp-category-title">Каталоги MCP серверов</h3>';
        html += '<div class="mp-catalogs-grid">';
        _catalogs.forEach(function(cat) {
            html += '<a href="' + _escHtml(cat.url) + '" target="_blank" rel="noopener noreferrer" class="mp-catalog-card mp-trust-' + cat.trust + '">';
            html += '<div class="mp-catalog-header">';
            html += '<span class="mp-catalog-icon">' + cat.icon + '</span>';
            html += '<span class="mp-catalog-name">' + _escHtml(cat.name) + '</span>';
            html += '<span class="mp-catalog-trust">' + _escHtml(cat.trustLabel) + '</span>';
            html += '</div>';
            html += '<p class="mp-catalog-desc">' + _escHtml(cat.desc) + '</p>';
            html += '<div class="mp-catalog-tip">' + _escHtml(cat.tip) + '</div>';
            html += '</a>';
        });
        html += '</div></div>';
        return html;
    }

    // ── MCP Factory (Custom Server Builder) ────────────────────────────────

    var _factoryTools = [];
    var _factoryStep = 1;

    function _renderFactorySection() {
        return (
            '<div class="mf-section">' +
                '<div class="mf-header" id="mf-toggle">' +
                    '<div class="mf-header-left">' +
                        '<span class="mf-icon">&#9889;</span>' +
                        '<span class="mf-title">Создать свой MCP</span>' +
                    '</div>' +
                    '<span class="mf-chevron" id="mf-chevron">&#9660;</span>' +
                '</div>' +
                '<div class="mf-body" id="mf-body" style="display:none">' +
                    '<div class="mf-hint">Создай кастомный MCP сервер под свою задачу. NEXUS сгенерирует код, ты редактируешь логику, деплоишь одной кнопкой.</div>' +
                    '<div id="mf-wizard"></div>' +
                    '<div id="mf-custom-list"></div>' +
                '</div>' +
            '</div>'
        );
    }

    function _renderWizard(container) {
        _factoryStep = 1;
        _factoryTools = [];
        container.innerHTML = _wizardStep1Html();
        _bindStep1(container);
    }

    function _wizardStep1Html() {
        return (
            '<div class="mf-wizard">' +
                '<div class="mf-step-indicator">Шаг 1 из 3 &mdash; Основное</div>' +
                '<label class="mf-label">Название сервера' +
                    '<input class="crud-input mf-input" id="mf-name" placeholder="sheets-crm, bookmarks, todo-api">' +
                    '<span class="mf-tip">Только строчные буквы, цифры, дефисы. Пример: <b>my-crm</b></span>' +
                '</label>' +
                '<label class="mf-label">Описание &mdash; что делает сервер' +
                    '<input class="crud-input mf-input" id="mf-desc" placeholder="Управление клиентами в Google Sheets">' +
                    '<span class="mf-tip">Кратко, по сути. Это попадёт в документацию сервера.</span>' +
                '</label>' +
                '<label class="mf-label">pip-зависимости <span style="color:var(--text-muted);font-weight:normal">(необязательно)</span>' +
                    '<input class="crud-input mf-input" id="mf-requirements" placeholder="httpx, beautifulsoup4, pandas>=2.0">' +
                    '<span class="mf-tip">Через запятую. Автоматически определятся из импортов, если не указать.</span>' +
                '</label>' +
                '<div class="mf-actions">' +
                    '<button class="crud-btn-submit mf-btn-next" id="mf-next1">Далее &rarr;</button>' +
                '</div>' +
            '</div>'
        );
    }

    function _bindStep1(container) {
        container.querySelector('#mf-next1').onclick = function() {
            var name = container.querySelector('#mf-name').value.trim();
            var desc = container.querySelector('#mf-desc').value.trim();
            var reqs = container.querySelector('#mf-requirements').value.trim();
            if (!name) { _shakeInput(container.querySelector('#mf-name')); return; }
            if (!/^[a-z][a-z0-9_-]*$/.test(name)) {
                _shakeInput(container.querySelector('#mf-name'));
                return;
            }
            if (!desc) { _shakeInput(container.querySelector('#mf-desc')); return; }
            _factoryStep = 2;
            container.dataset.name = name;
            container.dataset.desc = desc;
            container.dataset.requirements = reqs;
            container.innerHTML = _wizardStep2Html();
            _bindStep2(container);
        };
    }

    function _wizardStep2Html() {
        return (
            '<div class="mf-wizard">' +
                '<div class="mf-step-indicator">Шаг 2 из 3 &mdash; Инструменты</div>' +
                '<div class="mf-hint">Добавь функции, которые сервер будет предоставлять. Используй snake_case.</div>' +
                '<div class="mf-tools-add">' +
                    '<input class="crud-input mf-input" id="mf-tool-input" placeholder="add_bookmark">' +
                    '<button class="crud-btn-submit mf-btn-add" id="mf-tool-add">+</button>' +
                '</div>' +
                '<div class="mf-templates">' +
                    '<span class="mf-template-label">Шаблоны:</span>' +
                    '<button class="mf-tpl-btn" data-tpl="crud">CRUD (add, list, update, delete)</button>' +
                    '<button class="mf-tpl-btn" data-tpl="read">Read-only (get, list, search)</button>' +
                    '<button class="mf-tpl-btn" data-tpl="api">API (fetch, send, check_status)</button>' +
                '</div>' +
                '<div class="mf-tools-list" id="mf-tools-list"></div>' +
                '<div class="mf-actions">' +
                    '<button class="crud-btn-cancel mf-btn-back" id="mf-back2">&larr; Назад</button>' +
                    '<button class="crud-btn-submit mf-btn-next" id="mf-next2">Далее &rarr;</button>' +
                '</div>' +
            '</div>'
        );
    }

    var _toolTemplates = {
        crud: ['add_{x}', 'list_{x}s', 'update_{x}', 'delete_{x}'],
        read: ['get_{x}', 'list_{x}s', 'search_{x}s'],
        api:  ['fetch_{x}', 'send_{x}', 'check_{x}_status']
    };

    function _bindStep2(container) {
        var input = container.querySelector('#mf-tool-input');
        var addBtn = container.querySelector('#mf-tool-add');
        var listEl = container.querySelector('#mf-tools-list');

        function addTool(name) {
            name = name.trim().toLowerCase().replace(/[^a-z0-9_]/g, '_');
            if (!name || _factoryTools.indexOf(name) !== -1) return;
            _factoryTools.push(name);
            _renderToolsList(listEl);
        }

        addBtn.onclick = function() {
            addTool(input.value);
            input.value = '';
            input.focus();
        };
        input.onkeydown = function(e) {
            if (e.key === 'Enter') { addBtn.click(); e.preventDefault(); }
        };

        // Template buttons
        container.querySelectorAll('.mf-tpl-btn').forEach(function(btn) {
            btn.onclick = function() {
                var tpl = btn.dataset.tpl;
                var entity = (container.dataset.name || 'item').replace(/-/g, '_');
                (_toolTemplates[tpl] || []).forEach(function(t) {
                    addTool(t.replace(/\{x\}/g, entity));
                });
            };
        });

        container.querySelector('#mf-back2').onclick = function() {
            _factoryStep = 1;
            container.innerHTML = _wizardStep1Html();
            container.querySelector('#mf-name').value = container.dataset.name || '';
            container.querySelector('#mf-desc').value = container.dataset.desc || '';
            container.querySelector('#mf-requirements').value = container.dataset.requirements || '';
            _bindStep1(container);
        };

        container.querySelector('#mf-next2').onclick = function() {
            if (_factoryTools.length === 0) {
                _shakeInput(input);
                return;
            }
            _factoryStep = 3;
            container.innerHTML = _wizardStep3Html(container.dataset.name, container.dataset.desc, container.dataset.requirements);
            _bindStep3(container);
        };

        _renderToolsList(listEl);
    }

    function _renderToolsList(el) {
        if (!_factoryTools.length) {
            el.innerHTML = '<div class="mf-tools-empty">Нет инструментов. Добавь хотя бы один.</div>';
            return;
        }
        var html = '';
        _factoryTools.forEach(function(t, i) {
            html += '<span class="mf-tool-tag">' + _escHtml(t) +
                '<span class="mf-tool-remove" data-idx="' + i + '">&times;</span></span>';
        });
        el.innerHTML = html;
        el.querySelectorAll('.mf-tool-remove').forEach(function(btn) {
            btn.onclick = function() {
                _factoryTools.splice(parseInt(btn.dataset.idx), 1);
                _renderToolsList(el);
            };
        });
    }

    function _wizardStep3Html(name, desc, reqs) {
        var reqsHtml = '';
        if (reqs) {
            reqsHtml = '<div class="mf-review-row"><span class="mf-review-label">pip-зависимости:</span> <code class="mf-code">' + _escHtml(reqs) + '</code></div>';
        } else {
            reqsHtml = '<div class="mf-review-row"><span class="mf-review-label">pip-зависимости:</span> <span style="color:var(--text-muted)">авто (из импортов при деплое)</span></div>';
        }
        return (
            '<div class="mf-wizard">' +
                '<div class="mf-step-indicator">Шаг 3 из 3 &mdash; Подтверждение</div>' +
                '<div class="mf-review">' +
                    '<div class="mf-review-row"><span class="mf-review-label">Сервер:</span> <b>' + _escHtml(name) + '</b></div>' +
                    '<div class="mf-review-row"><span class="mf-review-label">Описание:</span> ' + _escHtml(desc) + '</div>' +
                    '<div class="mf-review-row"><span class="mf-review-label">Инструменты (' + _factoryTools.length + '):</span></div>' +
                    '<div class="mf-review-tools">' + _factoryTools.map(function(t) {
                        return '<code class="mf-code">' + _escHtml(t) + '</code>';
                    }).join(' ') + '</div>' +
                    reqsHtml +
                '</div>' +
                '<label class="mf-label mf-ai-toggle" style="display:flex;align-items:center;gap:8px;margin:12px 0">' +
                    '<input type="checkbox" id="mf-use-llm" checked>' +
                    '<span>Сгенерировать реализацию с помощью AI</span>' +
                '</label>' +
                '<div class="mf-hint" id="mf-ai-hint">AI напишет рабочий код вместо заглушек. Если AI недоступен — будут заглушки.</div>' +
                '<div id="mf-create-status"></div>' +
                '<div class="mf-actions">' +
                    '<button class="crud-btn-cancel mf-btn-back" id="mf-back3">&larr; Назад</button>' +
                    '<button class="crud-btn-submit mf-btn-create" id="mf-create">Создать сервер</button>' +
                '</div>' +
            '</div>'
        );
    }

    function _bindStep3(container) {
        container.querySelector('#mf-back3').onclick = function() {
            _factoryStep = 2;
            container.innerHTML = _wizardStep2Html();
            _bindStep2(container);
        };

        container.querySelector('#mf-create').onclick = async function() {
            var btn = this;
            btn.disabled = true;
            btn.textContent = 'Создаю...';
            var statusEl = container.querySelector('#mf-create-status');
            statusEl.innerHTML = '';
            try {
                var useLlm = container.querySelector('#mf-use-llm') ? container.querySelector('#mf-use-llm').checked : false;
                var resp = await NexusAPI.post('/api/mcp/factory/create', {
                    name: container.dataset.name,
                    description: container.dataset.desc,
                    tools: _factoryTools.join(','),
                    use_llm: useLlm,
                    requirements: container.dataset.requirements || ''
                });
                var aiInfo = (resp.message && resp.message.indexOf('AI-generated') !== -1) ? ' AI сгенерировал реализацию.' : '';
                statusEl.innerHTML = '<div class="mf-success">&#10003; Сервер создан!' + aiInfo + ' Проверь код, затем нажми &laquo;Деплой&raquo; в списке ниже.</div>';
                btn.style.display = 'none';
                _loadCustomList(container.closest('.mf-section').querySelector('#mf-custom-list'));
            } catch(e) {
                statusEl.innerHTML = '<div class="mf-error">' + _escHtml(e.message || String(e)) + '</div>';
                btn.disabled = false;
                btn.textContent = 'Создать сервер';
            }
        };
    }

    async function _loadCustomList(el) {
        try {
            var data = await NexusAPI.get('/api/mcp/factory/servers');
            var servers = data.servers || [];
            if (!servers.length) {
                el.innerHTML = '';
                return;
            }
            var html = '<div class="mf-list-title">Мои серверы</div>';
            servers.forEach(function(s) {
                var statusClass = s.deployed ? 'mf-badge-live' : 'mf-badge-draft';
                var statusText = s.deployed ? 'LIVE' : 'DRAFT';
                html += '<div class="mf-server-card" data-name="' + _escHtml(s.name) + '">';
                html += '<div class="mf-server-top">';
                html += '<span class="mf-server-name">' + _escHtml(s.name) + '</span>';
                html += '<span class="mf-badge ' + statusClass + '">' + statusText + '</span>';
                html += '</div>';
                html += '<div class="mf-server-desc">' + _escHtml(s.description) + '</div>';
                html += '<div class="mf-server-tools">' + s.tools.map(function(t) {
                    return '<code class="mf-code-sm">' + _escHtml(t) + '</code>';
                }).join(' ') + '</div>';
                if (s.requirements && s.requirements.length > 0) {
                    html += '<div class="mf-server-reqs" style="margin-top:4px;font-size:0.78rem;color:var(--text-muted)">';
                    html += 'pip: ' + s.requirements.map(function(r) {
                        return '<code class="mf-code-sm">' + _escHtml(r) + '</code>';
                    }).join(' ');
                    html += '</div>';
                }
                html += '<div class="mf-server-status" data-name="' + _escHtml(s.name) + '"></div>';
                html += '<div class="mf-server-actions">';
                html += '<button class="mf-btn-code" data-name="' + _escHtml(s.name) + '">Код</button>';
                html += '<button class="mf-btn-validate" data-name="' + _escHtml(s.name) + '">Проверить</button>';
                html += '<label class="mf-runtime-label" title="Runtime: запуск сервера, tools/list, проверка ответа, shutdown">' +
                    '<input type="checkbox" class="mf-runtime-check" data-name="' + _escHtml(s.name) + '"> Runtime</label>';
                if (s.deployed) {
                    html += '<button class="mf-btn-redeploy" data-name="' + _escHtml(s.name) + '">Переподключить</button>';
                    html += '<button class="mf-btn-remove" data-name="' + _escHtml(s.name) + '">Отключить</button>';
                } else {
                    html += '<button class="mf-btn-deploy" data-name="' + _escHtml(s.name) + '">Деплой</button>';
                }
                html += '</div>';
                html += '</div>';
            });
            el.innerHTML = html;

            // Bind buttons
            el.querySelectorAll('.mf-btn-deploy').forEach(function(btn) {
                btn.onclick = async function() {
                    var serverName = btn.dataset.name;
                    var statusEl = el.querySelector('.mf-server-status[data-name="' + serverName + '"]');
                    btn.disabled = true;
                    btn.textContent = 'Устанавливаю зависимости...';
                    if (statusEl) statusEl.innerHTML = '<span style="color:var(--text-muted);font-size:0.78rem"><span class="loading-spinner" style="width:12px;height:12px;display:inline-block;vertical-align:middle;margin-right:4px"></span>pip install + подключение...</span>';
                    try {
                        var resp = await NexusAPI.post('/api/mcp/factory/deploy/' + encodeURIComponent(serverName));
                        if (statusEl && resp.message) {
                            statusEl.innerHTML = '<span style="color:#4ade80;font-size:0.78rem">&#10003; ' + _escHtml(resp.message) + '</span>';
                        }
                        setTimeout(function() { _loadCustomList(el); }, 1500);
                    } catch(e) {
                        var errMsg = e.message || String(e);
                        if (statusEl) {
                            var isPipError = errMsg.indexOf('pip install') !== -1 || errMsg.indexOf('dependency') !== -1;
                            statusEl.innerHTML = '<span style="color:#f87171;font-size:0.78rem">&#10007; ' +
                                (isPipError ? 'Ошибка установки зависимостей: ' : 'Ошибка деплоя: ') +
                                _escHtml(errMsg) + '</span>';
                        }
                        btn.textContent = 'Деплой';
                        btn.disabled = false;
                    }
                };
            });

            el.querySelectorAll('.mf-btn-remove').forEach(function(btn) {
                btn.onclick = async function() {
                    btn.disabled = true;
                    btn.textContent = 'Отключаю...';
                    try {
                        await NexusAPI.post('/api/mcp/factory/remove/' + encodeURIComponent(btn.dataset.name));
                        _loadCustomList(el);
                    } catch(e) {
                        btn.textContent = 'Ошибка';
                        setTimeout(function() { btn.textContent = 'Отключить'; btn.disabled = false; }, 2000);
                    }
                };
            });

            el.querySelectorAll('.mf-btn-validate').forEach(function(btn) {
                btn.onclick = async function() {
                    btn.disabled = true;
                    var runtimeCheck = el.querySelector('.mf-runtime-check[data-name="' + btn.dataset.name + '"]');
                    var useRuntime = runtimeCheck && runtimeCheck.checked;
                    btn.textContent = useRuntime ? 'Runtime-проверка...' : 'Проверяю...';
                    var statusEl = el.querySelector('.mf-server-status[data-name="' + btn.dataset.name + '"]');
                    try {
                        var resp = await NexusAPI.post(
                            '/api/mcp/factory/validate/' + encodeURIComponent(btn.dataset.name),
                            { runtime: useRuntime }
                        );
                        var stepsHtml = '';
                        if (resp.steps && resp.steps.length) {
                            stepsHtml = '<div class="mf-validation-steps" style="margin-top:6px;font-size:0.78rem;line-height:1.5">';
                            resp.steps.forEach(function(step) {
                                var icon = step.ok ? '&#10003;' : '&#10007;';
                                var color = step.ok ? '#4ade80' : '#f87171';
                                stepsHtml += '<div style="color:' + color + '">'
                                    + icon + ' <strong>' + _escHtml(step.name) + '</strong>: '
                                    + _escHtml(step.detail) + '</div>';
                            });
                            stepsHtml += '</div>';
                        }
                        if (statusEl) {
                            var msgColor = resp.ok ? '#4ade80' : '#f87171';
                            var msgIcon = resp.ok ? '&#10003;' : '&#10007;';
                            statusEl.innerHTML = '<span style="color:' + msgColor + '">'
                                + msgIcon + ' ' + _escHtml(resp.message) + '</span>' + stepsHtml;
                        }
                    } catch(e) {
                        if (statusEl) statusEl.innerHTML = '<span style="color:#f87171">&#10007; ' + _escHtml(e.message || String(e)) + '</span>';
                    }
                    btn.textContent = 'Проверить';
                    btn.disabled = false;
                };
            });

            el.querySelectorAll('.mf-btn-redeploy').forEach(function(btn) {
                btn.onclick = async function() {
                    btn.disabled = true;
                    btn.textContent = 'Обновляю зависимости...';
                    var statusEl = el.querySelector('.mf-server-status[data-name="' + btn.dataset.name + '"]');
                    if (statusEl) statusEl.innerHTML = '<span style="color:var(--text-muted);font-size:0.78rem"><span class="loading-spinner" style="width:12px;height:12px;display:inline-block;vertical-align:middle;margin-right:4px"></span>pip install + переподключение...</span>';
                    try {
                        var resp = await NexusAPI.post('/api/mcp/factory/redeploy/' + encodeURIComponent(btn.dataset.name));
                        if (statusEl) statusEl.innerHTML = '<span style="color:#4ade80">&#10003; ' + _escHtml(resp.message || 'Переподключено') + '</span>';
                        setTimeout(function() { if (statusEl) statusEl.innerHTML = ''; }, 4000);
                    } catch(e) {
                        if (statusEl) statusEl.innerHTML = '<span style="color:#f87171">&#10007; ' + _escHtml(e.message || String(e)) + '</span>';
                    }
                    btn.textContent = 'Переподключить';
                    btn.disabled = false;
                };
            });

            el.querySelectorAll('.mf-btn-code').forEach(function(btn) {
                btn.onclick = async function() {
                    _showCodeModal(btn.dataset.name, el);
                };
            });

        } catch(e) {
            el.innerHTML = '';
        }
    }

    async function _showCodeModal(serverName, listEl) {
        var overlay = document.createElement('div');
        overlay.className = 'modal-overlay';

        var modal = document.createElement('div');
        modal.className = 'modal-card mf-code-modal';

        modal.innerHTML =
            '<h3 style="margin-bottom:12px">' + _escHtml(serverName) + '/server.py</h3>' +
            '<div class="mf-code-loading"><span class="loading-spinner"></span></div>';
        overlay.appendChild(modal);
        document.body.appendChild(overlay);

        overlay.addEventListener('click', function(e) {
            if (e.target === overlay) document.body.removeChild(overlay);
        });

        try {
            var data = await NexusAPI.get('/api/mcp/factory/code/' + encodeURIComponent(serverName));
            modal.innerHTML =
                '<div class="mf-code-header">' +
                    '<h3>' + _escHtml(serverName) + '/server.py</h3>' +
                    '<div class="mf-code-header-actions">' +
                        '<button class="crud-btn-cancel mf-code-close" id="mf-code-close">Закрыть</button>' +
                        '<button class="crud-btn-submit mf-code-save" id="mf-code-save">Сохранить</button>' +
                    '</div>' +
                '</div>' +
                '<textarea class="mf-code-editor" id="mf-code-editor" spellcheck="false">' + _escHtml(data.code) + '</textarea>' +
                '<div class="mf-code-hint">Отредактируй код и нажми &laquo;Сохранить&raquo;. После сохранения — задеплой сервер.</div>' +
                '<div id="mf-code-status"></div>';

            modal.querySelector('#mf-code-close').onclick = function() {
                document.body.removeChild(overlay);
            };

            modal.querySelector('#mf-code-save').onclick = async function() {
                var saveBtn = this;
                var code = modal.querySelector('#mf-code-editor').value;
                var statusEl = modal.querySelector('#mf-code-status');
                saveBtn.disabled = true;
                saveBtn.textContent = 'Сохраняю...';
                try {
                    await NexusAPI.put('/api/mcp/factory/code/' + encodeURIComponent(serverName), { code: code });
                    statusEl.innerHTML = '<div class="mf-success" style="margin-top:8px">&#10003; Сохранено</div>';
                    saveBtn.textContent = 'Сохранить';
                    saveBtn.disabled = false;
                    setTimeout(function() { statusEl.innerHTML = ''; }, 2000);
                } catch(e) {
                    statusEl.innerHTML = '<div class="mf-error" style="margin-top:8px">' + _escHtml(e.message || String(e)) + '</div>';
                    saveBtn.textContent = 'Сохранить';
                    saveBtn.disabled = false;
                }
            };

        } catch(e) {
            modal.innerHTML = '<div class="mf-error">Ошибка: ' + _escHtml(e.message || String(e)) + '</div>' +
                '<button class="crud-btn-cancel" onclick="this.closest(\'.modal-overlay\').remove()">Закрыть</button>';
        }
    }

    function _shakeInput(el) {
        el.classList.add('mf-shake');
        setTimeout(function() { el.classList.remove('mf-shake'); }, 400);
    }

    // ── Main render ─────────────────────────────────────────────────────────

    async function render(container) {
        container.innerHTML =
            '<h2 class="section-title">&#127978; Маркетплейс MCP</h2>' +
            _renderFactorySection() +
            _renderCatalogs() +
            '<div class="mp-search-bar">' +
            '<input class="crud-input" id="mp-search-input" placeholder="Поиск MCP серверов...">' +
            '</div>' +
            '<div id="mp-results"></div>';

        // Factory toggle
        var toggle = container.querySelector('#mf-toggle');
        var body = container.querySelector('#mf-body');
        var chevron = container.querySelector('#mf-chevron');
        var wizardEl = container.querySelector('#mf-wizard');
        var listEl = container.querySelector('#mf-custom-list');

        toggle.onclick = function() {
            var open = body.style.display !== 'none';
            body.style.display = open ? 'none' : 'block';
            chevron.innerHTML = open ? '&#9660;' : '&#9650;';
            if (!open) {
                _renderWizard(wizardEl);
                _loadCustomList(listEl);
            }
        };

        // Marketplace search
        var input = container.querySelector('#mp-search-input');
        var resultsEl = container.querySelector('#mp-results');

        _loadFeatured(resultsEl);

        input.addEventListener('input', function() {
            var q = input.value.trim();
            clearTimeout(_debounceTimer);
            if (!q) {
                _loadFeatured(resultsEl);
                return;
            }
            _debounceTimer = setTimeout(function() { _search(q, resultsEl); }, 300);
        });
    }

    return { render: render };
})();
