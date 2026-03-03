window.NexusArchitecture = (function () {
    const GROUP_COLORS = {
        engine: '#00e5c8',
        capabilities: '#7c5dfa',
        data: '#f0a030',
        interface: '#4a9eff',
        intelligence: '#ff4466',
    };
    const STATUS_COLORS = { healthy: '#00e5c8', needs_work: '#f0a030', planned: '#555' };
    const IMP_STATUS_COLORS = {
        pending: '#888', accepted: '#4a9eff', in_progress: '#f0a030', done: '#00e5c8', rejected: '#ff4466',
    };
    const IMP_STATUS_LABELS = {
        pending: 'Ожидает', accepted: 'Принято', in_progress: 'В работе', done: 'Готово', rejected: 'Отклонено',
    };
    const NODE_R_MIN = 25, NODE_R_MAX = 55;

    let _svg, _sim, _container, _selectedNode = null, _graphData = null, _audit = null;
    let _locMin = 0, _locMax = 1;

    function _cacheLocRange(nodes) {
        const all = (nodes || []).map(n => (n.metrics && n.metrics.loc) || 0);
        _locMin = Math.min(...all);
        _locMax = Math.max(...all);
    }

    function _nodeRadius(d) {
        if (!d.metrics || !d.metrics.loc) return NODE_R_MIN;
        if (_locMax === _locMin) return (NODE_R_MIN + NODE_R_MAX) / 2;
        return NODE_R_MIN + ((d.metrics.loc - _locMin) / (_locMax - _locMin)) * (NODE_R_MAX - NODE_R_MIN);
    }

    function _color(d) { return GROUP_COLORS[d.group] || '#888'; }

    function _esc(str) {
        if (!str) return '';
        var d = document.createElement('div');
        d.textContent = str;
        return d.innerHTML;
    }

    function _buildDefs(svg) {
        const defs = svg.append('defs');

        Object.entries(GROUP_COLORS).forEach(([grp, color]) => {
            defs.append('marker')
                .attr('id', 'arrow-' + grp)
                .attr('viewBox', '0 -5 10 10')
                .attr('refX', 10).attr('refY', 0)
                .attr('markerWidth', 6).attr('markerHeight', 6)
                .attr('orient', 'auto')
                .append('path')
                .attr('d', 'M0,-5L10,0L0,5')
                .attr('fill', color)
                .attr('opacity', 0.6);
        });

        Object.entries(GROUP_COLORS).forEach(([grp, color]) => {
            const filter = defs.append('filter').attr('id', 'glow-' + grp).attr('x', '-50%').attr('y', '-50%').attr('width', '200%').attr('height', '200%');
            filter.append('feGaussianBlur').attr('stdDeviation', '4').attr('result', 'blur');
            const merge = filter.append('feMerge');
            merge.append('feMergeNode').attr('in', 'blur');
            merge.append('feMergeNode').attr('in', 'SourceGraphic');
        });

        const pulse = defs.append('filter').attr('id', 'glow-pulse').attr('x', '-60%').attr('y', '-60%').attr('width', '220%').attr('height', '220%');
        pulse.append('feGaussianBlur').attr('stdDeviation', '6').attr('result', 'blur');
        const pm = pulse.append('feMerge');
        pm.append('feMergeNode').attr('in', 'blur');
        pm.append('feMergeNode').attr('in', 'SourceGraphic');

        const pat = defs.append('pattern').attr('id', 'dotgrid').attr('x', 0).attr('y', 0).attr('width', 28).attr('height', 28).attr('patternUnits', 'userSpaceOnUse');
        pat.append('circle').attr('cx', 14).attr('cy', 14).attr('r', 0.8).attr('fill', 'rgba(255,255,255,0.04)');

        Object.entries(GROUP_COLORS).forEach(([grp, color]) => {
            const grad = defs.append('linearGradient').attr('id', 'edge-grad-' + grp).attr('gradientUnits', 'userSpaceOnUse');
            grad.append('stop').attr('offset', '0%').attr('stop-color', color).attr('stop-opacity', 0.5);
            grad.append('stop').attr('offset', '100%').attr('stop-color', color).attr('stop-opacity', 0.1);
        });
    }

    function _buildLegend(svg, width, height) {
        const g = svg.append('g').attr('class', 'legend').attr('transform', `translate(20, ${height - 130})`);
        const W = 160, H = 108;

        g.append('rect').attr('width', W).attr('height', H).attr('rx', 12)
            .attr('fill', 'rgba(12,12,22,0.85)').attr('stroke', 'rgba(255,255,255,0.06)').attr('stroke-width', 1);

        g.append('text').text('Groups').attr('x', 12).attr('y', 20).attr('fill', '#999').attr('font-size', 11).attr('font-family', 'Inter, sans-serif');

        const groups = Object.entries(GROUP_COLORS);
        groups.forEach(([grp, color], i) => {
            const row = g.append('g').attr('transform', `translate(12, ${30 + i * 14})`);
            row.append('circle').attr('r', 5).attr('cx', 5).attr('cy', 0).attr('fill', color).attr('opacity', 0.85);
            row.append('text').text(grp).attr('x', 14).attr('y', 4).attr('fill', '#ccc').attr('font-size', 10).attr('font-family', 'Inter, sans-serif');
        });

        g.append('text').text('Status').attr('x', 88).attr('y', 20).attr('fill', '#999').attr('font-size', 11).attr('font-family', 'Inter, sans-serif');
        [['healthy', '#00e5c8'], ['needs_work', '#f0a030'], ['planned', '#555']].forEach(([s, c], i) => {
            const row = g.append('g').attr('transform', `translate(88, ${30 + i * 14})`);
            row.append('circle').attr('r', 4).attr('cx', 4).attr('cy', 0).attr('fill', c);
            const label = s === 'needs_work' ? 'needs work' : s;
            row.append('text').text(label).attr('x', 12).attr('y', 4).attr('fill', '#ccc').attr('font-size', 10).attr('font-family', 'Inter, sans-serif');
        });
    }

    function _buildPanel(container) {
        const panel = document.createElement('div');
        panel.id = 'arch-panel';
        panel.style.cssText = `
            position:absolute; top:0; right:-340px; width:320px; height:100%;
            background:rgba(10,10,20,0.92); border-left:1px solid rgba(255,255,255,0.07);
            backdrop-filter:blur(16px); transition:right 0.3s cubic-bezier(.4,0,.2,1);
            overflow-y:auto; z-index:10; font-family:Inter,sans-serif; color:#e0e0e0;
        `;
        container.appendChild(panel);
        return panel;
    }

    function _renderAuditSummary(container, audit) {
        var old = container.querySelector('.arch-audit-summary-wrap');
        if (old) old.remove();
        if (!audit || !audit.totals) return;

        var totals = audit.totals;
        var top = (((audit.hotspots || {}).modules) || []).slice(0, 3);
        var wrap = document.createElement('div');
        wrap.className = 'arch-audit-summary-wrap';
        wrap.style.cssText = 'padding:0 14px 10px 14px;';
        wrap.innerHTML =
            '<div class="arch-audit-summary" style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:8px;">' +
                '<div style="padding:8px 12px;border:1px solid rgba(255,255,255,0.07);border-radius:10px;background:rgba(255,255,255,0.03);">' +
                    '<div style="font-size:10px;color:#777;">Architecture score</div>' +
                    '<div style="font-size:18px;font-weight:700;color:#00e5c8;">' + _esc(String(totals.architecture_score || 0)) + '</div>' +
                '</div>' +
                '<div style="padding:8px 12px;border:1px solid rgba(255,255,255,0.07);border-radius:10px;background:rgba(255,255,255,0.03);">' +
                    '<div style="font-size:10px;color:#777;">Modules</div>' +
                    '<div style="font-size:18px;font-weight:700;color:#4a9eff;">' + _esc(String(totals.modules || 0)) + '</div>' +
                '</div>' +
                '<div style="padding:8px 12px;border:1px solid rgba(255,255,255,0.07);border-radius:10px;background:rgba(255,255,255,0.03);">' +
                    '<div style="font-size:10px;color:#777;">Total LOC</div>' +
                    '<div style="font-size:18px;font-weight:700;color:#f0a030;">' + _esc(String(totals.loc || 0)) + '</div>' +
                '</div>' +
            '</div>' +
            (top.length ? ('<div style="padding:10px;border:1px solid rgba(255,68,102,0.25);border-radius:10px;background:rgba(255,68,102,0.06);">' +
                '<div style="font-size:11px;color:#ff98aa;text-transform:uppercase;letter-spacing:0.08em;margin-bottom:6px;">Optimization hotspots</div>' +
                top.map(function(h) {
                    return '<div style="font-size:12px;color:#e0e0e0;margin-bottom:4px;">' +
                        _esc(h.module) + ': ' + _esc(String(h.loc)) + ' LOC, score ' + _esc(String(h.health_score)) +
                    '</div>';
                }).join('') +
            '</div>') : '');
        container.appendChild(wrap);
    }

    function _buildDiscussPrompt(node, impItems, action) {
        var label = node.label || node.id;
        var desc = node.description || '';
        var loc = (node.metrics && node.metrics.loc) || '?';
        var files = (node.metrics && node.metrics.files) || '?';
        var classes = (node.metrics && node.metrics.classes) || '?';
        var status = node.status || 'unknown';
        var impList = (impItems && impItems.length)
            ? impItems.map(function(i) { return i.title; }).join(', ')
            : '';
        if (action === 'discuss') {
            return 'Давай обсудим модуль ' + label + ' в NEXUS. ' + desc + '. Метрики: ' + loc + ' LOC, ' + files + ' файлов. Статус: ' + status + '. Какие есть мысли по развитию?';
        }
        if (action === 'problems') {
            return 'Проанализируй проблемы модуля ' + label + ': ' + desc + '. Метрики: ' + loc + '/' + files + '/' + classes + '. Статус: ' + status + (impList ? '. ' + impList : '') + '. Какие проблемы видишь и как их решить?';
        }
        if (action === 'improve') {
            return 'Предложи улучшения для модуля ' + label + ': ' + desc + '. Текущие идеи: ' + (impList || 'нет') + '. Предложи конкретные варианты с приоритетами.';
        }
        return '';
    }

    function _buildImprovementPrompt(node, item, intent) {
        var label = node.label || node.id;
        var title = item.title || '';
        var desc = item.description || '';
        var priority = item.priority || '';
        var effort = item.effort || '';
        var category = item.category || '';
        if (intent === 'discuss') {
            return 'Давай обсудим улучшение для модуля ' + label + ': \u00ab' + title + '\u00bb. ' +
                (desc ? desc + '. ' : '') +
                'Приоритет: ' + priority + ', трудозатраты: ' + effort +
                (category ? ', категория: ' + category : '') +
                '. Как лучше подойти к реализации этого улучшения?';
        }
        if (intent === 'implement') {
            return 'Начинаю работу над улучшением модуля ' + label + ': \u00ab' + title + '\u00bb. ' +
                (desc ? desc + '. ' : '') +
                'Приоритет: ' + priority + ', трудозатраты: ' + effort +
                (category ? ', категория: ' + category : '') +
                '. Давай составим план реализации и начнём.';
        }
        return '';
    }

    function _showImprovementActionModal(item, node, newStatus, listEl, moduleId, priColor, effortColor) {
        var title = _esc(item.title || 'Улучшение');
        var desc = item.description ? _esc(item.description) : '';
        var stColor = IMP_STATUS_COLORS[newStatus] || '#888';
        var stLabel = IMP_STATUS_LABELS[newStatus] || newStatus;

        var actionsHtml = '';
        if (newStatus === 'accepted') {
            actionsHtml =
                '<button class="imp-modal-btn imp-modal-btn-discuss" data-intent="discuss">\uD83D\uDCAC \u041E\u0431\u0441\u0443\u0434\u0438\u0442\u044C \u0441 \u041D\u0435\u043A\u0441\u0443\u0441\u043E\u043C</button>' +
                '<button class="imp-modal-btn imp-modal-btn-start">\u25B6 \u041D\u0430\u0447\u0430\u0442\u044C \u0440\u0430\u0431\u043E\u0442\u0443</button>' +
                '<button class="imp-modal-btn imp-modal-btn-close">\u0417\u0430\u043A\u0440\u044B\u0442\u044C</button>';
        } else if (newStatus === 'in_progress') {
            actionsHtml =
                '<button class="imp-modal-btn imp-modal-btn-discuss" data-intent="implement">\uD83D\uDCAC \u041E\u0431\u0441\u0443\u0434\u0438\u0442\u044C \u0440\u0435\u0430\u043B\u0438\u0437\u0430\u0446\u0438\u044E</button>' +
                '<button class="imp-modal-btn imp-modal-btn-close">\u0417\u0430\u043A\u0440\u044B\u0442\u044C</button>';
        }

        var overlay = document.createElement('div');
        overlay.className = 'imp-modal-overlay';
        overlay.innerHTML =
            '<div class="imp-modal-card">' +
                '<div class="imp-modal-header">' +
                    '<span class="imp-modal-icon">\u2705</span>' +
                    '<span class="imp-modal-title">' + title + '</span>' +
                    '<button class="imp-modal-close">&times;</button>' +
                '</div>' +
                '<div class="imp-modal-body">' +
                    '<div class="imp-modal-status" style="color:' + stColor + ';">' +
                        '\u0421\u0442\u0430\u0442\u0443\u0441 \u043E\u0431\u043D\u043E\u0432\u043B\u0451\u043D: ' + stLabel +
                    '</div>' +
                    (desc ? '<p class="imp-modal-desc">' + desc + '</p>' : '') +
                '</div>' +
                '<div class="imp-modal-actions">' + actionsHtml + '</div>' +
            '</div>';

        document.body.appendChild(overlay);
        requestAnimationFrame(function() { overlay.classList.add('visible'); });

        function dismiss() {
            overlay.classList.remove('visible');
            overlay.classList.add('hiding');
            setTimeout(function() {
                if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
            }, 300);
        }

        overlay.querySelector('.imp-modal-close').addEventListener('click', dismiss);
        var closeBtn = overlay.querySelector('.imp-modal-btn-close');
        if (closeBtn) closeBtn.addEventListener('click', dismiss);

        overlay.addEventListener('click', function(e) {
            if (e.target === overlay) dismiss();
        });

        function onKey(e) {
            if (e.key === 'Escape') { dismiss(); document.removeEventListener('keydown', onKey); }
        }
        document.addEventListener('keydown', onKey);

        var discussBtn = overlay.querySelector('.imp-modal-btn-discuss');
        if (discussBtn) {
            discussBtn.addEventListener('click', function() {
                var intent = this.dataset.intent || 'discuss';
                var prompt = _buildImprovementPrompt(node, item, intent);
                dismiss();
                setTimeout(function() {
                    NexusApp.navigate('chat');
                    setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
                }, 300);
            });
        }

        var startBtn = overlay.querySelector('.imp-modal-btn-start');
        if (startBtn) {
            startBtn.addEventListener('click', function() {
                startBtn.disabled = true;
                startBtn.textContent = '...';
                NexusAPI.patch('/api/architecture/improvements/' + item.id, { status: 'in_progress' }).then(function() {
                    dismiss();
                    NexusAPI.get('/api/architecture/improvements/' + moduleId).then(function(data) {
                        _renderImpList(listEl, (data && data.improvements) || [], moduleId, node, priColor, effortColor);
                    });
                    if (window.NexusApp && NexusApp.showToast) {
                        NexusApp.showToast('\u0423\u043B\u0443\u0447\u0448\u0435\u043D\u0438\u0435 \u00ab' + (item.title || '') + '\u00bb \u043F\u0435\u0440\u0435\u0432\u0435\u0434\u0435\u043D\u043E \u0432 \u0440\u0430\u0431\u043E\u0442\u0443');
                    }
                }).catch(function(err) {
                    startBtn.disabled = false;
                    startBtn.textContent = '\u25B6 \u041D\u0430\u0447\u0430\u0442\u044C \u0440\u0430\u0431\u043E\u0442\u0443';
                    if (window.NexusApp && NexusApp.showToast) {
                        NexusApp.showToast('\u041E\u0448\u0438\u0431\u043A\u0430: ' + (err.message || err));
                    }
                });
            });
        }
    }

    function _renderImprovementCard(item, priColor, effortColor) {
        var st = item.status || 'pending';
        var stColor = IMP_STATUS_COLORS[st] || '#888';
        var stLabel = IMP_STATUS_LABELS[st] || st;
        var rejected = st === 'rejected';

        var actions = '';
        if (st === 'pending') {
            actions = '<button class="imp-action-btn imp-accept" data-id="' + item.id + '" data-status="accepted">&#10003; Принять</button>' +
                      '<button class="imp-action-btn imp-reject" data-id="' + item.id + '" data-status="rejected">&#10007; Отклонить</button>';
        } else if (st === 'accepted') {
            actions = '<button class="imp-action-btn imp-start" data-id="' + item.id + '" data-status="in_progress">&#9654; В работу</button>' +
                      '<button class="imp-action-btn imp-reject" data-id="' + item.id + '" data-status="rejected">&#10007; Отклонить</button>';
        } else if (st === 'in_progress') {
            actions = '<button class="imp-action-btn imp-done" data-id="' + item.id + '" data-status="done">&#10003; Готово</button>';
        } else if (st === 'done' || st === 'rejected') {
            actions = '<button class="imp-action-btn imp-revert" data-id="' + item.id + '" data-status="pending">&#8617; Вернуть</button>';
        }

        return '<div class="imp-card" style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.06);border-radius:10px;padding:12px;margin-bottom:8px;' + (rejected ? 'opacity:0.5;' : '') + '">' +
            '<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px;">' +
                '<span style="font-size:13px;font-weight:600;' + (rejected ? 'text-decoration:line-through;' : '') + '">' + _esc(item.title) + '</span>' +
                '<span style="padding:2px 8px;border-radius:4px;font-size:9px;font-weight:600;white-space:nowrap;background:' + stColor + '22;color:' + stColor + ';border:1px solid ' + stColor + '44;">' + stLabel + '</span>' +
            '</div>' +
            (item.description ? '<p style="font-size:12px;color:#888;line-height:1.4;margin-bottom:8px;">' + _esc(item.description) + '</p>' : '') +
            '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">' +
                '<span style="padding:2px 8px;border-radius:4px;font-size:10px;font-weight:600;background:' + ((priColor[item.priority] || '#888') + '22') + ';color:' + (priColor[item.priority] || '#888') + ';">' + _esc(item.priority || '') + '</span>' +
                (item.effort ? '<span style="padding:2px 8px;border-radius:4px;font-size:10px;font-weight:600;background:' + ((effortColor[item.effort] || '#888') + '22') + ';color:' + (effortColor[item.effort] || '#888') + ';">effort: ' + _esc(item.effort) + '</span>' : '') +
                (item.category ? '<span style="padding:2px 8px;border-radius:4px;font-size:10px;background:rgba(255,255,255,0.06);color:#888;">' + _esc(item.category) + '</span>' : '') +
                (item.source === 'ai' ? '<span style="padding:2px 8px;border-radius:4px;font-size:10px;background:rgba(124,93,250,0.15);color:#7c5dfa;">AI</span>' : '') +
            '</div>' +
            '<div style="display:flex;gap:6px;">' + actions + '</div>' +
        '</div>';
    }

    function _showPanel(panel, node) {
        const color = _color(node);
        const priColor = { high: '#ff4466', medium: '#f0a030', low: '#00e5c8' };
        const effortColor = { high: '#ff4466', medium: '#f0a030', low: '#7c5dfa' };
        var moduleId = node.id;
        var candidates = ((node.metrics && node.metrics.optimization_candidates) || []).slice(0, 4);
        var issues = ((node.metrics && node.metrics.issues) || []).slice(0, 3);
        var health = (node.metrics && node.metrics.health_score) || 0;
        var deps = (node.metrics && node.metrics.outbound_deps) || 0;
        var maxFn = (node.metrics && node.metrics.max_function_loc) || 0;

        // Build header + metrics (static part)
        panel.innerHTML =
            '<div style="padding:20px;">' +
                '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;">' +
                    '<div style="display:flex;align-items:center;gap:10px;">' +
                        '<span style="font-size:26px;">' + (node.icon || '\u2699') + '</span>' +
                        '<div>' +
                            '<div style="font-size:16px;font-weight:600;color:' + color + ';">' + _esc(node.label || node.id) + '</div>' +
                            '<div style="font-size:11px;color:#666;text-transform:uppercase;letter-spacing:1px;">' + _esc(node.group || '') + '</div>' +
                        '</div>' +
                    '</div>' +
                    '<button id="arch-panel-close" style="background:none;border:none;color:#666;font-size:20px;cursor:pointer;padding:4px 8px;">&times;</button>' +
                '</div>' +
                (node.description ? '<p style="font-size:13px;color:#aaa;line-height:1.5;margin-bottom:16px;">' + _esc(node.description) + '</p>' : '') +
                '<div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin-bottom:16px;">' +
                    [['LOC', node.metrics && node.metrics.loc], ['Files', node.metrics && node.metrics.files], ['Classes', node.metrics && node.metrics.classes]].map(function(pair) {
                        return '<div style="background:rgba(255,255,255,0.04);border-radius:8px;padding:10px 8px;text-align:center;">' +
                            '<div style="font-size:18px;font-weight:700;color:' + color + ';">' + (pair[1] != null ? pair[1] : '\u2014') + '</div>' +
                            '<div style="font-size:10px;color:#666;margin-top:2px;">' + pair[0] + '</div>' +
                        '</div>';
                    }).join('') +
                '</div>' +
                '<div style="margin-bottom:16px;">' +
                    '<span style="display:inline-block;padding:4px 10px;border-radius:20px;font-size:11px;font-weight:600;' +
                        'background:' + (STATUS_COLORS[node.status] || '#555') + '22;' +
                        'color:' + (STATUS_COLORS[node.status] || '#999') + ';' +
                        'border:1px solid ' + (STATUS_COLORS[node.status] || '#555') + '44;">' +
                        _esc(node.status || 'unknown') +
                    '</span>' +
                '</div>' +
                '<div style="margin-bottom:14px;padding:10px;border:1px solid rgba(255,255,255,0.07);border-radius:10px;background:rgba(255,255,255,0.03);">' +
                    '<div style="font-size:11px;color:#777;margin-bottom:6px;text-transform:uppercase;letter-spacing:0.08em;">Audit</div>' +
                    '<div style="display:flex;gap:12px;flex-wrap:wrap;margin-bottom:8px;">' +
                        '<span style="font-size:12px;color:#00e5c8;">score: ' + _esc(String(health)) + '</span>' +
                        '<span style="font-size:12px;color:#4a9eff;">deps: ' + _esc(String(deps)) + '</span>' +
                        '<span style="font-size:12px;color:#f0a030;">max fn: ' + _esc(String(maxFn)) + '</span>' +
                    '</div>' +
                    (issues.length ? ('<div style="font-size:12px;color:#ff98aa;line-height:1.45;">' + issues.map(function(it) { return _esc(it.title || 'Issue'); }).join(' · ') + '</div>') : '<div style="font-size:12px;color:#888;">No critical issues detected.</div>') +
                    (candidates.length ? ('<ul style="margin:8px 0 0 18px;padding:0;color:#ccc;font-size:12px;line-height:1.45;">' + candidates.map(function(it) { return '<li>' + _esc(it) + '</li>'; }).join('') + '</ul>') : '') +
                '</div>' +
                '<div id="arch-improvements-section"></div>' +
                '<div style="display:flex;flex-direction:column;gap:8px;margin-top:16px;border-top:1px solid rgba(255,255,255,0.06);padding-top:16px;">' +
                    '<button class="arch-discuss-btn" data-action="discuss">\uD83D\uDCAC \u041E\u0431\u0441\u0443\u0434\u0438\u0442\u044C \u0441 \u041D\u0435\u043A\u0441\u0443\u0441\u043E\u043C</button>' +
                    '<button class="arch-discuss-btn" data-action="problems">\uD83D\uDD0D \u0410\u043D\u0430\u043B\u0438\u0437 \u043F\u0440\u043E\u0431\u043B\u0435\u043C</button>' +
                    '<button class="arch-discuss-btn" data-action="improve">\u2728 \u0412\u0430\u0440\u0438\u0430\u043D\u0442\u044B \u0443\u043B\u0443\u0447\u0448\u0435\u043D\u0438\u0439</button>' +
                '</div>' +
            '</div>';

        panel.style.right = '0';
        panel.querySelector('#arch-panel-close').addEventListener('click', function() { _hidePanel(panel); });

        // Load improvements dynamically
        var impSection = panel.querySelector('#arch-improvements-section');
        _loadImprovements(impSection, moduleId, node, priColor, effortColor);

        // Discussion buttons
        panel.querySelectorAll('.arch-discuss-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                var action = this.dataset.action;
                var impCards = impSection.querySelectorAll('.imp-card');
                var impItems = [];
                // Just pass empty — prompt builder handles it
                var prompt = _buildDiscussPrompt(node, impItems, action);
                NexusApp.navigate('chat');
                setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
            });
        });
    }

    function _loadImprovements(container, moduleId, node, priColor, effortColor) {
        container.innerHTML =
            '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">' +
                '<div style="font-size:12px;color:#666;text-transform:uppercase;letter-spacing:1px;">Улучшения</div>' +
                '<button id="arch-research-btn" style="display:flex;align-items:center;gap:6px;padding:6px 12px;border:1px solid rgba(124,93,250,0.3);border-radius:8px;background:rgba(124,93,250,0.1);color:#7c5dfa;font-size:11px;font-weight:600;cursor:pointer;font-family:Inter,sans-serif;">' +
                    '\uD83D\uDD2C \u0413\u043B\u0443\u0431\u043E\u043A\u0438\u0439 \u0430\u043D\u0430\u043B\u0438\u0437' +
                '</button>' +
            '</div>' +
            '<div id="arch-imp-list" style="margin-bottom:8px;">' +
                '<div style="text-align:center;padding:16px;color:#555;font-size:12px;">Загрузка...</div>' +
            '</div>';

        var listEl = container.querySelector('#arch-imp-list');
        var researchBtn = container.querySelector('#arch-research-btn');

        // Fetch improvements
        NexusAPI.get('/api/architecture/improvements/' + moduleId).then(function(data) {
            var items = (data && data.improvements) || [];
            _renderImpList(listEl, items, moduleId, node, priColor, effortColor);
        }).catch(function() {
            listEl.innerHTML = '<div style="text-align:center;padding:16px;color:#ff4466;font-size:12px;">Ошибка загрузки</div>';
        });

        // Research button
        researchBtn.addEventListener('click', function() {
            if (researchBtn.disabled) return;
            researchBtn.disabled = true;
            researchBtn.style.opacity = '0.5';
            researchBtn.innerHTML = '<span style="display:inline-block;width:12px;height:12px;border:2px solid rgba(124,93,250,0.3);border-top-color:#7c5dfa;border-radius:50%;animation:arch-spin 0.8s linear infinite;"></span> \u0410\u043D\u0430\u043B\u0438\u0437\u0438\u0440\u0443\u044E...';

            NexusAPI.post('/api/architecture/research/' + moduleId).then(function(data) {
                researchBtn.disabled = false;
                researchBtn.style.opacity = '1';
                researchBtn.innerHTML = '\uD83D\uDD2C \u0413\u043B\u0443\u0431\u043E\u043A\u0438\u0439 \u0430\u043D\u0430\u043B\u0438\u0437';
                // Reload all improvements
                NexusAPI.get('/api/architecture/improvements/' + moduleId).then(function(data2) {
                    var items = (data2 && data2.improvements) || [];
                    _renderImpList(listEl, items, moduleId, node, priColor, effortColor);
                });
                if (window.NexusApp && NexusApp.showToast) {
                    NexusApp.showToast('Анализ завершён, найдено ' + ((data.improvements || []).length) + ' улучшений');
                }
            }).catch(function(err) {
                researchBtn.disabled = false;
                researchBtn.style.opacity = '1';
                researchBtn.innerHTML = '\uD83D\uDD2C \u0413\u043B\u0443\u0431\u043E\u043A\u0438\u0439 \u0430\u043D\u0430\u043B\u0438\u0437';
                if (window.NexusApp && NexusApp.showToast) {
                    NexusApp.showToast('Ошибка анализа: ' + (err.message || err));
                }
            });
        });
    }

    function _renderImpList(listEl, items, moduleId, node, priColor, effortColor) {
        if (!items.length) {
            listEl.innerHTML = '<div style="text-align:center;padding:20px;color:#555;font-size:12px;">' +
                'Нет улучшений. Запустите глубокий анализ.' +
            '</div>';
            return;
        }

        listEl.innerHTML = items.map(function(item) {
            return _renderImprovementCard(item, priColor, effortColor);
        }).join('');

        // Bind action buttons
        listEl.querySelectorAll('.imp-action-btn').forEach(function(btn) {
            btn.addEventListener('click', function(e) {
                e.stopPropagation();
                var id = this.dataset.id;
                var newStatus = this.dataset.status;
                var self = this;
                self.disabled = true;
                self.style.opacity = '0.5';

                NexusAPI.patch('/api/architecture/improvements/' + id, { status: newStatus }).then(function(response) {
                    // Reload list
                    NexusAPI.get('/api/architecture/improvements/' + moduleId).then(function(data) {
                        _renderImpList(listEl, (data && data.improvements) || [], moduleId, node, priColor, effortColor);
                    });

                    var updatedItem = (response && response.improvement) || { id: id, title: '' };
                    if (newStatus === 'accepted' || newStatus === 'in_progress') {
                        _showImprovementActionModal(updatedItem, node, newStatus, listEl, moduleId, priColor, effortColor);
                    } else if (newStatus === 'rejected') {
                        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast('\u0423\u043B\u0443\u0447\u0448\u0435\u043D\u0438\u0435 \u043E\u0442\u043A\u043B\u043E\u043D\u0435\u043D\u043E');
                    } else if (newStatus === 'done') {
                        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast('\u2705 \u0423\u043B\u0443\u0447\u0448\u0435\u043D\u0438\u0435 \u0432\u044B\u043F\u043E\u043B\u043D\u0435\u043D\u043E!');
                    } else if (newStatus === 'pending') {
                        if (window.NexusApp && NexusApp.showToast) NexusApp.showToast('\u0423\u043B\u0443\u0447\u0448\u0435\u043D\u0438\u0435 \u0432\u043E\u0437\u0432\u0440\u0430\u0449\u0435\u043D\u043E \u0432 \u043E\u0436\u0438\u0434\u0430\u043D\u0438\u0435');
                    }
                }).catch(function(err) {
                    self.disabled = false;
                    self.style.opacity = '1';
                    if (window.NexusApp && NexusApp.showToast) NexusApp.showToast('\u041E\u0448\u0438\u0431\u043A\u0430: ' + (err.message || err));
                });
            });
        });
    }

    function _hidePanel(panel) {
        panel.style.right = '-340px';
        _selectedNode = null;
        if (_svg) {
            _svg.selectAll('.node-group').classed('selected', false);
            _svg.selectAll('.node-circle').attr('stroke-width', 1.5).attr('stroke-opacity', 0.5);
        }
    }

    function render(container) {
        container.innerHTML = '';
        container.style.cssText = 'display:flex;flex-direction:column;height:100%;';

        var headerRow = document.createElement('div');
        headerRow.className = 'section-header-row';
        headerRow.innerHTML = '<h2 class="section-title">\uD83D\uDD2C \u0410\u0440\u0445\u0438\u0442\u0435\u043A\u0442\u0443\u0440\u0430</h2><div style="display:flex;gap:8px;"><button class="what-is-btn" id="arch-refresh-btn">Refresh</button><button class="what-is-btn" id="arch-explain-btn">\u2753 \u0427\u0442\u043E \u044D\u0442\u043E?</button></div>';
        container.appendChild(headerRow);

        headerRow.querySelector('#arch-explain-btn').addEventListener('click', function() {
            var prompt = 'Объясни архитектуру NEXUS: из каких модулей состоит система, как они взаимодействуют, и какова роль каждого компонента?';
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });
        var refreshBtn = headerRow.querySelector('#arch-refresh-btn');

        var graphWrap = document.createElement('div');
        graphWrap.style.cssText = 'position:relative;flex:1;';
        container.appendChild(graphWrap);

        const W = graphWrap.clientWidth || container.clientWidth || 900;
        const H = graphWrap.clientHeight || container.clientHeight || 600;

        const panel = _buildPanel(graphWrap);

        graphWrap.addEventListener('click', function(e) {
            if (!e.target.closest('#arch-panel') && !e.target.closest('.node-group')) {
                _hidePanel(panel);
            }
        });

        const loading = document.createElement('div');
        loading.style.cssText = 'position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);text-align:center;';
        loading.innerHTML = '<div style="width:40px;height:40px;border:2px solid rgba(0,229,200,0.15);border-top-color:#00e5c8;border-radius:50%;animation:arch-spin 0.8s linear infinite;margin:0 auto 12px;"></div><div style="color:#666;font-size:13px;font-family:Inter,sans-serif;">Loading architecture...</div>';
        graphWrap.appendChild(loading);

        function loadArchitecture(refresh) {
            if (refresh && refreshBtn) {
                refreshBtn.disabled = true;
                refreshBtn.textContent = '...';
            }
            NexusAPI.get('/api/architecture' + (refresh ? '?refresh=1' : '')).then(function(data) {
                if (loading.parentNode === graphWrap) graphWrap.removeChild(loading);
                graphWrap.querySelectorAll('svg').forEach(function(el) { el.remove(); });
                _graphData = data;
                _audit = data && data.audit ? data.audit : null;
                _renderAuditSummary(container, _audit);
                _drawGraph(graphWrap, panel, data, W, H);
            }).catch(function(err) {
                loading.innerHTML = '<div style="color:#ff4466;font-family:Inter,sans-serif;">Failed to load architecture data</div>';
                console.error('Architecture load error:', err);
            }).finally(function() {
                if (refreshBtn) {
                    refreshBtn.disabled = false;
                    refreshBtn.textContent = 'Refresh';
                }
            });
        }

        refreshBtn.addEventListener('click', function() { loadArchitecture(true); });
        loadArchitecture(false);
    }

    function _drawGraph(container, panel, data, W, H) {
        const nodes = (data.nodes || []).map(d => Object.assign({}, d));
        const edges = (data.edges || []).map(d => Object.assign({}, d));
        _cacheLocRange(nodes);

        const svg = d3.select(container).append('svg')
            .attr('width', '100%')
            .attr('height', '100%')
            .attr('viewBox', `0 0 ${W} ${H}`)
            .style('background', 'transparent');
        _svg = svg;

        _buildDefs(svg);

        svg.append('rect').attr('width', W).attr('height', H).attr('fill', 'url(#dotgrid)');

        const zoomG = svg.append('g').attr('class', 'zoom-root');

        const zoom = d3.zoom().scaleExtent([0.3, 3]).on('zoom', (event) => {
            zoomG.attr('transform', event.transform);
        });
        svg.call(zoom);
        svg.on('dblclick.zoom', null);

        const edgeG = zoomG.append('g').attr('class', 'edges');
        const nodeG = zoomG.append('g').attr('class', 'nodes');

        const nodeById = {};
        nodes.forEach(n => { nodeById[n.id] = n; });

        const sim = d3.forceSimulation(nodes)
            .force('link', d3.forceLink(edges).id(d => d.id).distance(d => {
                const sr = _nodeRadius(nodeById[d.source.id || d.source]);
                const tr = _nodeRadius(nodeById[d.target.id || d.target]);
                return sr + tr + 80;
            }).strength(0.4))
            .force('charge', d3.forceManyBody().strength(-320))
            .force('center', d3.forceCenter(W / 2, H / 2))
            .force('collision', d3.forceCollide().radius(d => _nodeRadius(d) + 20))
            .force('group', (alpha) => {
                const groupCenters = {};
                nodes.forEach(n => {
                    if (!groupCenters[n.group]) groupCenters[n.group] = { x: 0, y: 0, count: 0 };
                    groupCenters[n.group].x += n.x || 0;
                    groupCenters[n.group].y += n.y || 0;
                    groupCenters[n.group].count++;
                });
                Object.values(groupCenters).forEach(gc => { gc.x /= gc.count; gc.y /= gc.count; });
                nodes.forEach(n => {
                    const gc = groupCenters[n.group];
                    if (gc) {
                        n.vx = (n.vx || 0) + (gc.x - (n.x || 0)) * alpha * 0.12;
                        n.vy = (n.vy || 0) + (gc.y - (n.y || 0)) * alpha * 0.12;
                    }
                });
            });
        _sim = sim;

        nodes.forEach(n => {
            if (n.x_hint != null) n.x = n.x_hint * W;
            if (n.y_hint != null) n.y = n.y_hint * H;
        });

        const link = edgeG.selectAll('.edge')
            .data(edges).enter().append('g').attr('class', 'edge');

        const linkPath = link.append('path')
            .attr('fill', 'none')
            .attr('stroke', d => {
                const src = nodeById[d.source.id || d.source];
                return src ? _color(src) : '#888';
            })
            .attr('stroke-opacity', 0.18)
            .attr('stroke-width', 1.5)
            .attr('stroke-dasharray', '6 4')
            .style('animation', 'arch-flow 2s linear infinite')
            .attr('marker-end', d => {
                const src = nodeById[d.source.id || d.source];
                const grp = src ? src.group : 'engine';
                return `url(#arrow-${grp})`;
            });

        const nodeGroup = nodeG.selectAll('.node-group')
            .data(nodes).enter().append('g')
            .attr('class', 'node-group')
            .style('cursor', 'pointer')
            .call(d3.drag()
                .on('start', (event, d) => { if (!event.active) sim.alphaTarget(0.15).restart(); d.fx = d.x; d.fy = d.y; })
                .on('drag', (event, d) => { d.fx = event.x; d.fy = event.y; })
                .on('end', (event, d) => { if (!event.active) sim.alphaTarget(0); d.fx = null; d.fy = null; })
            );

        nodeGroup.append('circle')
            .attr('class', 'node-glow')
            .attr('r', d => _nodeRadius(d) + 8)
            .attr('fill', 'none')
            .attr('stroke', d => _color(d))
            .attr('stroke-width', 6)
            .attr('stroke-opacity', 0)
            .attr('filter', d => `url(#glow-${d.group})`);

        nodeGroup.append('circle')
            .attr('class', 'node-circle')
            .attr('r', d => _nodeRadius(d))
            .attr('fill', d => {
                const c = _color(d);
                return `rgba(${_hexToRgb(c)}, 0.1)`;
            })
            .attr('stroke', d => _color(d))
            .attr('stroke-width', 1.5)
            .attr('stroke-opacity', 0.5)
            .attr('filter', d => d.id === 'core' ? 'url(#glow-pulse)' : `url(#glow-${d.group})`);

        nodeGroup.append('text')
            .attr('class', 'node-icon')
            .attr('text-anchor', 'middle')
            .attr('dominant-baseline', 'middle')
            .attr('y', -2)
            .attr('font-size', d => Math.max(14, _nodeRadius(d) * 0.65))
            .style('user-select', 'none')
            .text(d => d.icon || '');

        nodeGroup.append('text')
            .attr('class', 'node-label')
            .attr('text-anchor', 'middle')
            .attr('dy', d => _nodeRadius(d) + 14)
            .attr('fill', '#ccc')
            .attr('font-size', 11)
            .attr('font-family', 'Inter, sans-serif')
            .style('user-select', 'none')
            .text(d => d.label || d.id);

        nodeGroup.append('circle')
            .attr('class', 'node-status')
            .attr('r', 5)
            .attr('cx', d => _nodeRadius(d) * 0.7)
            .attr('cy', d => -_nodeRadius(d) * 0.7)
            .attr('fill', d => STATUS_COLORS[d.status] || '#555')
            .attr('stroke', '#060609')
            .attr('stroke-width', 1.5);

        nodeGroup.filter(d => d.id === 'core').select('.node-circle')
            .style('animation', 'arch-pulse 2.2s ease-in-out infinite');

        nodeGroup.on('mouseenter', function(event, d) {
            const self = d3.select(this);
            self.select('.node-glow').transition().duration(200).attr('stroke-opacity', 0.35);
            self.select('.node-circle').transition().duration(200).attr('stroke-width', 2.5).attr('stroke-opacity', 0.9);

            const connectedIds = new Set([d.id]);
            edges.forEach(e => {
                const sid = e.source.id || e.source, tid = e.target.id || e.target;
                if (sid === d.id) connectedIds.add(tid);
                if (tid === d.id) connectedIds.add(sid);
            });

            nodeG.selectAll('.node-group').classed('dimmed', nd => !connectedIds.has(nd.id));
            nodeG.selectAll('.node-group.dimmed').style('opacity', 0.25);
            nodeG.selectAll('.node-group:not(.dimmed)').style('opacity', 1);

            linkPath.transition().duration(200)
                .attr('stroke-opacity', e => {
                    const sid = e.source.id || e.source, tid = e.target.id || e.target;
                    return (sid === d.id || tid === d.id) ? 0.7 : 0.04;
                });
        })
        .on('mouseleave', function() {
            nodeG.selectAll('.node-group').classed('dimmed', false).style('opacity', 1);
            d3.select(this).select('.node-glow').transition().duration(300).attr('stroke-opacity', 0);
            d3.select(this).select('.node-circle').transition().duration(300).attr('stroke-width', 1.5).attr('stroke-opacity', 0.5);
            linkPath.transition().duration(300).attr('stroke-opacity', 0.18);
        })
        .on('click', function(event, d) {
            event.stopPropagation();
            _selectedNode = d;
            _svg.selectAll('.node-circle').attr('stroke-width', 1.5).attr('stroke-opacity', 0.5);
            d3.select(this).select('.node-circle').attr('stroke-width', 2.5).attr('stroke-opacity', 1);
            _showPanel(panel, d);
        });

        sim.on('tick', function() {
            linkPath.attr('d', function(d) {
                const sx = d.source.x, sy = d.source.y, tx = d.target.x, ty = d.target.y;
                const dx = tx - sx, dy = ty - sy;
                const dr = Math.sqrt(dx * dx + dy * dy) * 0.6;
                const sr = _nodeRadius(d.source), tr = _nodeRadius(d.target);
                const angle = Math.atan2(dy, dx);
                const x1 = sx + Math.cos(angle) * sr;
                const y1 = sy + Math.sin(angle) * sr;
                const x2 = tx - Math.cos(angle) * (tr + 8);
                const y2 = ty - Math.sin(angle) * (tr + 8);
                return `M${x1},${y1} A${dr},${dr} 0 0,1 ${x2},${y2}`;
            });
            nodeGroup.attr('transform', d => `translate(${d.x},${d.y})`);
        });

        _buildLegend(svg, W, H);
    }

    function _hexToRgb(hex) {
        const r = parseInt(hex.slice(1, 3), 16);
        const g = parseInt(hex.slice(3, 5), 16);
        const b = parseInt(hex.slice(5, 7), 16);
        return `${r},${g},${b}`;
    }

    return { render };
})();
