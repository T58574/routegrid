window.NexusGraph = (function () {
    let _svg, _simulation, _graphData = { nodes: [], edges: [] };
    let _filters = { session: true, note: true, topic: true };
    let _dateFilter = null;
    let _initialized = false;
    let _container = null;
    let _tooltip = null;

    // ── Colors ─────────────────────────────────────────────────────
    const NODE_COLOR = { session: '#4488ff', note: '#44cc88', topic: '#888888' };
    const LINK_COLOR = {
        shared_topic: '#444444',
        note_from_session: '#333366',
        macro_used_in_session: '#663366',
        reminder_from_note: '#336666',
    };

    function _nodeRadius(d) {
        if (d.type === 'session') return 8 + (d.size || 1) * 2;
        if (d.type === 'topic')   return 6 + (d.size || 1) * 1.5;
        return 8 + (d.size || 1) * 2; // note uses half-side = radius equiv
    }

    function _noteSize(d) { return 16 + (d.size || 1) * 4; }

    function _hexPath(cx, cy, r) {
        const pts = [];
        for (let i = 0; i < 6; i++) {
            const a = Math.PI / 180 * (60 * i - 30);
            pts.push((cx + r * Math.cos(a)) + ',' + (cy + r * Math.sin(a)));
        }
        return 'M' + pts.join('L') + 'Z';
    }

    function _isIsolated(d) { return (!d.size || d.size <= 1); }

    function _linkColor(d) { return LINK_COLOR[d.type] || '#444'; }

    // ── Public ─────────────────────────────────────────────────────
    async function init() {
        if (_initialized) { await refresh(); return; }
        _initialized = true;
        await refresh();
    }

    async function refresh() {
        try {
            const data = await NexusAPI.get('/api/graph');
            _graphData = data;
            _draw(data);
        } catch (e) {
            console.error('Graph load error:', e);
        }
    }

    // ── Graph prompt ───────────────────────────────────────────────
    function _buildGraphPrompt(data) {
        var nodes = (data && data.nodes) || [];
        var edges = (data && data.edges) || [];
        var sessions = nodes.filter(function(n) { return n.type === 'session'; }).length;
        var notes = nodes.filter(function(n) { return n.type === 'note'; }).length;
        var topics = nodes.filter(function(n) { return n.type === 'topic'; }).length;
        return 'Объясни мне вкладку Граф знаний в NEXUS на основе данных: ' +
            sessions + ' сессий, ' + notes + ' заметок, ' + topics + ' топиков, ' + edges.length + ' связей. ' +
            'Что это показывает и как пользоваться?';
    }

    // ── Render ─────────────────────────────────────────────────────
    function render(container) {
        _container = container;
        container.innerHTML =
            '<div class="section-header-row">' +
                '<h2 class="section-title">🕸️ Граф знаний</h2>' +
                '<button class="what-is-btn" id="graph-explain-btn">❓ Что это?</button>' +
            '</div>' +
            '<div class="graph-filter-bar" id="graph-filters"></div>' +
            '<div id="graph-canvas" style="position:relative;flex:1;min-height:0;"></div>' +
            '<div class="graph-side-panel hidden" id="graph-side-panel"></div>';
        container.style.display = 'flex';
        container.style.flexDirection = 'column';
        container.style.height = '100%';
        _tooltip = document.createElement('div');
        _tooltip.className = 'graph-tooltip hidden';
        document.body.appendChild(_tooltip);

        var explainBtn = container.querySelector('#graph-explain-btn');
        explainBtn.addEventListener('click', function() {
            var prompt = _buildGraphPrompt(_graphData);
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });

        init();
    }

    // ── Draw ───────────────────────────────────────────────────────
    function _draw(data) {
        const canvas = document.getElementById('graph-canvas');
        if (!canvas) return;
        canvas.innerHTML = '';

        const MAX_NODES = 200;
        let nodes = (data.nodes || []).map(d => Object.assign({}, d));
        let edges = (data.edges || []).map(d => Object.assign({}, d));

        if (nodes.length > MAX_NODES) {
            // Keep nodes with most connections
            nodes.sort((a, b) => (b.size || 0) - (a.size || 0));
            const kept = new Set(nodes.slice(0, MAX_NODES).map(n => n.id));
            nodes = nodes.filter(n => kept.has(n.id));
            edges = edges.filter(e => kept.has(e.source) && kept.has(e.target));
            canvas.insertAdjacentHTML('beforeend',
                '<div style="position:absolute;top:8px;left:12px;font-size:11px;color:#f0a030;z-index:2;">' +
                'Показано ' + MAX_NODES + ' из ' + data.nodes.length + ' узлов (самые связанные)</div>');
        }

        const W = canvas.clientWidth || 900;
        const H = canvas.clientHeight || 560;

        const svg = d3.select(canvas).append('svg')
            .attr('width', '100%').attr('height', '100%')
            .attr('viewBox', '0 0 ' + W + ' ' + H);
        _svg = svg;

        const zoomG = svg.append('g').attr('class', 'zoom-root');
        const zoom = d3.zoom().scaleExtent([0.2, 4]).on('zoom', function (event) {
            zoomG.attr('transform', event.transform);
        });
        svg.call(zoom);

        const linkG = zoomG.append('g').attr('class', 'graph-links');
        const nodeG = zoomG.append('g').attr('class', 'graph-nodes');

        const link = linkG.selectAll('line').data(edges).enter().append('line')
            .attr('stroke', function (d) { return _linkColor(d); })
            .attr('stroke-width', function (d) { return 0.5 + (d.weight || 1) * 0.5; })
            .attr('stroke-opacity', 0.6);

        const nodeGroup = nodeG.selectAll('g').data(nodes).enter().append('g')
            .attr('class', function (d) { return 'graph-node-' + d.type; })
            .style('cursor', 'pointer')
            .style('opacity', function (d) { return _isIsolated(d) ? 0.35 : 1; })
            .call(d3.drag()
                .on('start', function (event, d) {
                    if (!event.active) _simulation.alphaTarget(0.2).restart();
                    d.fx = d.x; d.fy = d.y;
                })
                .on('drag', function (event, d) { d.fx = event.x; d.fy = event.y; })
                .on('end', function (event, d) {
                    if (!event.active) _simulation.alphaTarget(0);
                    d.fx = null; d.fy = null;
                })
            );

        _drawNode(nodeGroup);

        nodeGroup.on('mouseenter', function (event, d) { _showTooltip(event, d); })
                 .on('mousemove', function (event) { _moveTooltip(event); })
                 .on('mouseleave', function () { _hideTooltip(); })
                 .on('click', function (event, d) { event.stopPropagation(); _showSidePanel(d); });

        svg.on('click', function () { _closeSidePanel(); });

        _simulation = d3.forceSimulation(nodes)
            .force('link', d3.forceLink(edges).id(function (d) { return d.id; }).distance(80))
            .force('charge', d3.forceManyBody().strength(-200))
            .force('center', d3.forceCenter(W / 2, H / 2))
            .force('collision', d3.forceCollide(30));

        _simulation.on('tick', function () {
            link.attr('x1', function (d) { return d.source.x; })
                .attr('y1', function (d) { return d.source.y; })
                .attr('x2', function (d) { return d.target.x; })
                .attr('y2', function (d) { return d.target.y; });
            nodeGroup.attr('transform', function (d) { return 'translate(' + d.x + ',' + d.y + ')'; });
        });

        window.addEventListener('resize', function () {
            if (_simulation) _simulation.force('center', d3.forceCenter(
                (canvas.clientWidth || W) / 2, (canvas.clientHeight || H) / 2
            )).alpha(0.1).restart();
        });

        _renderFilters(nodes, edges, nodeGroup, link);
    }

    function _drawNode(selection) {
        // session → circle
        selection.filter(function (d) { return d.type === 'session'; })
            .append('circle')
            .attr('r', function (d) { return _nodeRadius(d); })
            .attr('fill', NODE_COLOR.session + '22')
            .attr('stroke', NODE_COLOR.session)
            .attr('stroke-width', 1.5);

        // note → rect
        selection.filter(function (d) { return d.type === 'note'; })
            .append('rect')
            .attr('width', function (d) { return _noteSize(d); })
            .attr('height', function (d) { return _noteSize(d); })
            .attr('x', function (d) { return -_noteSize(d) / 2; })
            .attr('y', function (d) { return -_noteSize(d) / 2; })
            .attr('fill', NODE_COLOR.note + '22')
            .attr('stroke', NODE_COLOR.note)
            .attr('stroke-width', 1.5);

        // topic → hexagon
        selection.filter(function (d) { return d.type === 'topic'; })
            .append('path')
            .attr('d', function (d) { return _hexPath(0, 0, _nodeRadius(d)); })
            .attr('fill', NODE_COLOR.topic + '22')
            .attr('stroke', NODE_COLOR.topic)
            .attr('stroke-width', 1.5);

        // label below
        selection.append('text')
            .attr('text-anchor', 'middle')
            .attr('dy', function (d) {
                if (d.type === 'note') return _noteSize(d) / 2 + 13;
                return _nodeRadius(d) + 13;
            })
            .attr('fill', '#aaa')
            .attr('font-size', 10)
            .attr('font-family', 'Inter, sans-serif')
            .style('user-select', 'none')
            .text(function (d) { return d.label || d.id; });
    }

    // ── Tooltip ────────────────────────────────────────────────────
    function _showTooltip(event, d) {
        if (!_tooltip) return;
        var dateStr = d.created_at ? new Date(d.created_at).toLocaleDateString('ru-RU') : '';
        _tooltip.innerHTML = '<strong>' + _esc(d.label || d.id) + '</strong>' +
            '<br><span style="color:#888">' + d.type + (dateStr ? ' · ' + dateStr : '') + '</span>';
        _tooltip.classList.remove('hidden');
        _moveTooltip(event);
    }

    function _moveTooltip(event) {
        if (!_tooltip) return;
        _tooltip.style.left = (event.clientX + 14) + 'px';
        _tooltip.style.top  = (event.clientY - 10) + 'px';
    }

    function _hideTooltip() {
        if (_tooltip) _tooltip.classList.add('hidden');
    }

    // ── Side panel ─────────────────────────────────────────────────
    async function _showSidePanel(d) {
        const panel = document.getElementById('graph-side-panel');
        if (!panel) return;
        panel.classList.remove('hidden');

        const typeLabel = { session: 'Session', note: 'Note', topic: 'Topic' };
        const color = NODE_COLOR[d.type] || '#888';
        const dateStr = d.created_at ? new Date(d.created_at).toLocaleDateString('ru-RU') : '';

        panel.innerHTML =
            '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">' +
                '<span style="font-size:15px;font-weight:600;color:' + color + '">' + _esc(d.label || d.id) + '</span>' +
                '<button id="graph-panel-close" style="background:none;border:none;color:#666;font-size:20px;cursor:pointer;">&times;</button>' +
            '</div>' +
            '<div style="margin-bottom:10px;">' +
                '<span style="padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;background:' + color + '22;color:' + color + ';border:1px solid ' + color + '44;">' +
                    (typeLabel[d.type] || d.type) +
                '</span>' +
                (dateStr ? '<span style="margin-left:8px;font-size:11px;color:#666;">' + dateStr + '</span>' : '') +
            '</div>' +
            '<div id="graph-panel-links" style="font-size:12px;color:#888;">Загрузка связей...</div>' +
            (d.type === 'session'
                ? '<button class="graph-open-session-btn" style="margin-top:12px;padding:6px 14px;background:#4488ff22;border:1px solid #4488ff44;border-radius:6px;color:#4488ff;cursor:pointer;font-size:12px;">Открыть в чате</button>'
                : '');

        panel.querySelector('#graph-panel-close').addEventListener('click', _closeSidePanel);

        if (d.type === 'session') {
            panel.querySelector('.graph-open-session-btn').addEventListener('click', function () {
                var sessionId = d.id.replace('session_', '');
                if (window.NexusSessions && window.NexusSessions.openSession) {
                    window.NexusSessions.openSession(sessionId);
                }
            });
        }

        try {
            var parts = d.id.split('_');
            var nodeType = parts[0];
            var nodeId   = parts.slice(1).join('_');
            var detail   = await NexusAPI.get('/api/graph/node/' + nodeType + '/' + nodeId);
            var linksEl  = panel.querySelector('#graph-panel-links');
            var links    = detail.links || [];
            if (links.length === 0) {
                linksEl.textContent = 'Нет связей';
            } else {
                linksEl.innerHTML = '<div style="margin-bottom:6px;color:#555;font-size:11px;text-transform:uppercase;letter-spacing:0.5px;">Связи (' + links.length + ')</div>' +
                    links.map(function (l) {
                        var other = l.source_id === nodeId ? l.target_type + '_' + l.target_id : l.source_type + '_' + l.source_id;
                        var lc = LINK_COLOR[l.link_type] || '#555';
                        return '<div style="padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.05);">' +
                            '<span style="color:' + lc + ';font-size:10px;">[' + _esc(l.link_type || '') + ']</span> ' +
                            '<span style="color:#ccc;">' + _esc(other) + '</span>' +
                        '</div>';
                    }).join('');
            }
        } catch (e) {
            var linksEl2 = panel.querySelector('#graph-panel-links');
            if (linksEl2) linksEl2.textContent = 'Не удалось загрузить связи';
        }
    }

    function _closeSidePanel() {
        var panel = document.getElementById('graph-side-panel');
        if (panel) panel.classList.add('hidden');
    }

    // ── Filters ────────────────────────────────────────────────────
    function _renderFilters(nodes, edges, nodeGroup, link) {
        var bar = document.getElementById('graph-filters');
        if (!bar) return;

        var dates = nodes.map(function (n) { return n.created_at ? new Date(n.created_at).getTime() : 0; }).filter(Boolean);
        var minDate = dates.length ? Math.min.apply(null, dates) : Date.now() - 30 * 86400000;
        var maxDate = Date.now();

        bar.innerHTML =
            '<label style="margin-right:12px;font-size:12px;">' +
                '<input type="checkbox" data-type="session" checked style="margin-right:4px;">Sessions' +
            '</label>' +
            '<label style="margin-right:12px;font-size:12px;">' +
                '<input type="checkbox" data-type="note" checked style="margin-right:4px;">Notes' +
            '</label>' +
            '<label style="margin-right:12px;font-size:12px;">' +
                '<input type="checkbox" data-type="topic" checked style="margin-right:4px;">Topics' +
            '</label>' +
            '<span style="font-size:12px;margin-right:6px;">С:</span>' +
            '<input type="range" id="graph-date-slider" min="' + minDate + '" max="' + maxDate + '" value="' + minDate + '" style="width:140px;margin-right:8px;">' +
            '<span id="graph-date-label" style="font-size:11px;color:#666;margin-right:12px;">Все время</span>' +
            '<button class="graph-focus-btn" id="graph-focus-week">Последняя неделя</button>';

        bar.querySelectorAll('input[type=checkbox]').forEach(function (cb) {
            cb.addEventListener('change', function () {
                _filters[this.dataset.type] = this.checked;
                _applyFilters(nodes, edges, nodeGroup, link);
            });
        });

        var slider = bar.querySelector('#graph-date-slider');
        var dateLabel = bar.querySelector('#graph-date-label');
        slider.addEventListener('input', function () {
            var val = parseInt(this.value);
            _dateFilter = val <= minDate + 1000 ? null : val;
            if (_dateFilter) {
                dateLabel.textContent = new Date(_dateFilter).toLocaleDateString('ru-RU');
            } else {
                dateLabel.textContent = 'Все время';
            }
            _applyFilters(nodes, edges, nodeGroup, link);
        });

        bar.querySelector('#graph-focus-week').addEventListener('click', function () {
            _focusLastWeek(nodes, edges, nodeGroup, link, slider, dateLabel, minDate);
        });
    }

    function _applyFilters(nodes, edges, nodeGroup, link) {
        nodeGroup.style('display', function (d) {
            if (!_filters[d.type]) return 'none';
            if (_dateFilter && d.created_at) {
                if (new Date(d.created_at).getTime() < _dateFilter) return 'none';
            }
            return null;
        });

        var visibleIds = new Set();
        nodes.forEach(function (n) {
            if (!_filters[n.type]) return;
            if (_dateFilter && n.created_at && new Date(n.created_at).getTime() < _dateFilter) return;
            visibleIds.add(n.id);
        });

        link.style('display', function (d) {
            var sid = d.source.id || d.source;
            var tid = d.target.id || d.target;
            return (visibleIds.has(sid) && visibleIds.has(tid)) ? null : 'none';
        });
    }

    function _focusLastWeek(nodes, edges, nodeGroup, link, slider, dateLabel, minDate) {
        var weekAgo = Date.now() - 7 * 86400 * 1000;
        _dateFilter = weekAgo;
        slider.value = weekAgo < minDate ? minDate : weekAgo;
        dateLabel.textContent = new Date(weekAgo).toLocaleDateString('ru-RU');

        nodeGroup.transition().duration(600)
            .style('opacity', function (d) {
                if (!_filters[d.type]) return 0;
                var t = d.created_at ? new Date(d.created_at).getTime() : 0;
                if (t && t < weekAgo) return 0.1;
                return _isIsolated(d) ? 0.35 : 1;
            });

        var visibleIds = new Set();
        nodes.forEach(function (n) {
            if (!_filters[n.type]) return;
            var t = n.created_at ? new Date(n.created_at).getTime() : 0;
            if (!t || t >= weekAgo) visibleIds.add(n.id);
        });

        link.transition().duration(600).style('opacity', function (d) {
            var sid = d.source.id || d.source;
            var tid = d.target.id || d.target;
            return (visibleIds.has(sid) && visibleIds.has(tid)) ? 0.6 : 0.05;
        });
    }

    function _esc(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    return { init, refresh, render };
})();
