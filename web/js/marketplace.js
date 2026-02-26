window.NexusMarketplace = (function() {

    function _escHtml(str) {
        if (!str) return '';
        return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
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
                var errMsg = resp.error ? _escHtml(resp.error) : 'причина неизвестна';
                _showStatus(card, '<span class="mp-status-icon mp-warn">⚠</span> Конфиг сохранён, но подключение не удалось:<br><span style="color:var(--text-muted);font-size:0.78rem">' + errMsg + '</span>');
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

    async function render(container) {
        container.innerHTML =
            '<h2 class="section-title">🏪 Маркетплейс MCP</h2>' +
            '<div class="mp-search-bar">' +
            '<input class="crud-input" id="mp-search-input" placeholder="Поиск MCP серверов...">' +
            '</div>' +
            '<div id="mp-results"></div>';

        var input = container.querySelector('#mp-search-input');
        var resultsEl = container.querySelector('#mp-results');

        // Load featured catalog on page open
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
