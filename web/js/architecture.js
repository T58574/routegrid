window.NexusArchitecture = (function () {
    const GROUP_COLORS = {
        engine: '#00e5c8',
        capabilities: '#7c5dfa',
        data: '#f0a030',
        interface: '#4a9eff',
        intelligence: '#ff4466',
    };
    const STATUS_COLORS = { healthy: '#00e5c8', needs_work: '#f0a030', planned: '#555' };
    const NODE_R_MIN = 25, NODE_R_MAX = 55;

    let _svg, _sim, _container, _selectedNode = null, _graphData = null;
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

    function _buildDefs(svg) {
        const defs = svg.append('defs');

        // Arrow markers per group color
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

        // Glow filters per group
        Object.entries(GROUP_COLORS).forEach(([grp, color]) => {
            const filter = defs.append('filter').attr('id', 'glow-' + grp).attr('x', '-50%').attr('y', '-50%').attr('width', '200%').attr('height', '200%');
            filter.append('feGaussianBlur').attr('stdDeviation', '4').attr('result', 'blur');
            const merge = filter.append('feMerge');
            merge.append('feMergeNode').attr('in', 'blur');
            merge.append('feMergeNode').attr('in', 'SourceGraphic');
        });

        // Pulse filter for core
        const pulse = defs.append('filter').attr('id', 'glow-pulse').attr('x', '-60%').attr('y', '-60%').attr('width', '220%').attr('height', '220%');
        pulse.append('feGaussianBlur').attr('stdDeviation', '6').attr('result', 'blur');
        const pm = pulse.append('feMerge');
        pm.append('feMergeNode').attr('in', 'blur');
        pm.append('feMergeNode').attr('in', 'SourceGraphic');

        // Dot grid pattern
        const pat = defs.append('pattern').attr('id', 'dotgrid').attr('x', 0).attr('y', 0).attr('width', 28).attr('height', 28).attr('patternUnits', 'userSpaceOnUse');
        pat.append('circle').attr('cx', 14).attr('cy', 14).attr('r', 0.8).attr('fill', 'rgba(255,255,255,0.04)');

        // Gradient per group (for edges)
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

        // Status legend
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

    function _buildDiscussPrompt(node, imps, action) {
        var label = node.label || node.id;
        var desc = node.description || '';
        var loc = (node.metrics && node.metrics.loc) || '?';
        var files = (node.metrics && node.metrics.files) || '?';
        var classes = (node.metrics && node.metrics.classes) || '?';
        var status = node.status || 'unknown';
        var impList = (imps && imps.items && imps.items.length)
            ? imps.items.map(function(i) { return i.title; }).join(', ')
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

    function _showPanel(panel, node, improvements) {
        const color = _color(node);
        const imps = (improvements || []).find(m => m.module === node.id);
        const priColor = { high: '#ff4466', medium: '#f0a030', low: '#00e5c8' };
        const effortColor = { high: '#ff4466', medium: '#f0a030', low: '#7c5dfa' };

        panel.innerHTML = `
            <div style="padding:20px;">
                <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;">
                    <div style="display:flex;align-items:center;gap:10px;">
                        <span style="font-size:26px;">${node.icon || '⚙'}</span>
                        <div>
                            <div style="font-size:16px;font-weight:600;color:${color};">${node.label || node.id}</div>
                            <div style="font-size:11px;color:#666;text-transform:uppercase;letter-spacing:1px;">${node.group || ''}</div>
                        </div>
                    </div>
                    <button id="arch-panel-close" style="background:none;border:none;color:#666;font-size:20px;cursor:pointer;padding:4px 8px;">&times;</button>
                </div>

                ${node.description ? `<p style="font-size:13px;color:#aaa;line-height:1.5;margin-bottom:16px;">${node.description}</p>` : ''}

                <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin-bottom:16px;">
                    ${[['LOC', node.metrics && node.metrics.loc], ['Files', node.metrics && node.metrics.files], ['Classes', node.metrics && node.metrics.classes]].map(([k, v]) => `
                        <div style="background:rgba(255,255,255,0.04);border-radius:8px;padding:10px 8px;text-align:center;">
                            <div style="font-size:18px;font-weight:700;color:${color};">${v != null ? v : '—'}</div>
                            <div style="font-size:10px;color:#666;margin-top:2px;">${k}</div>
                        </div>
                    `).join('')}
                </div>

                <div style="margin-bottom:16px;">
                    <span style="display:inline-block;padding:4px 10px;border-radius:20px;font-size:11px;font-weight:600;
                        background:${STATUS_COLORS[node.status] || '#555'}22;
                        color:${STATUS_COLORS[node.status] || '#999'};
                        border:1px solid ${STATUS_COLORS[node.status] || '#555'}44;">
                        ${node.status || 'unknown'}
                    </span>
                </div>

                ${imps && imps.items && imps.items.length ? `
                    <div>
                        <div style="font-size:12px;color:#666;text-transform:uppercase;letter-spacing:1px;margin-bottom:10px;">Research / Improvements</div>
                        ${imps.items.map(item => `
                            <div style="background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.06);border-radius:10px;padding:12px;margin-bottom:8px;">
                                <div style="display:flex;align-items:center;gap:6px;margin-bottom:6px;">
                                    <span style="font-size:13px;font-weight:600;">${item.title}</span>
                                </div>
                                ${item.description ? `<p style="font-size:12px;color:#888;line-height:1.4;margin-bottom:8px;">${item.description}</p>` : ''}
                                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                                    <span style="padding:2px 8px;border-radius:4px;font-size:10px;font-weight:600;
                                        background:${(priColor[item.priority] || '#888')}22;
                                        color:${priColor[item.priority] || '#888'};">
                                        ${item.priority || ''}
                                    </span>
                                    ${item.effort ? `<span style="padding:2px 8px;border-radius:4px;font-size:10px;font-weight:600;
                                        background:${(effortColor[item.effort] || '#888')}22;
                                        color:${effortColor[item.effort] || '#888'};">
                                        effort: ${item.effort}
                                    </span>` : ''}
                                    ${item.category ? `<span style="padding:2px 8px;border-radius:4px;font-size:10px;background:rgba(255,255,255,0.06);color:#888;">${item.category}</span>` : ''}
                                </div>
                            </div>
                        `).join('')}
                    </div>
                ` : ''}

                <div style="display:flex;flex-direction:column;gap:8px;margin-top:16px;border-top:1px solid rgba(255,255,255,0.06);padding-top:16px;">
                    <button class="arch-discuss-btn" data-action="discuss">💬 Обсудить с Нексусом</button>
                    <button class="arch-discuss-btn" data-action="problems">🔍 Анализ проблем</button>
                    <button class="arch-discuss-btn" data-action="improve">✨ Варианты улучшений</button>
                </div>
            </div>
        `;
        panel.style.right = '0';
        panel.querySelector('#arch-panel-close').addEventListener('click', () => _hidePanel(panel));
        panel.querySelectorAll('.arch-discuss-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                var action = this.dataset.action;
                var prompt = _buildDiscussPrompt(node, imps, action);
                NexusApp.navigate('chat');
                setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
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

        // Header row
        var headerRow = document.createElement('div');
        headerRow.className = 'section-header-row';
        headerRow.innerHTML = '<h2 class="section-title">🔬 Архитектура</h2><button class="what-is-btn" id="arch-explain-btn">❓ Что это?</button>';
        container.appendChild(headerRow);

        headerRow.querySelector('#arch-explain-btn').addEventListener('click', function() {
            var prompt = 'Объясни архитектуру NEXUS: из каких модулей состоит система, как они взаимодействуют, и какова роль каждого компонента?';
            NexusApp.navigate('chat');
            setTimeout(function() { NexusChat.sendQuickAction(prompt); }, 100);
        });

        // Graph wrapper
        var graphWrap = document.createElement('div');
        graphWrap.style.cssText = 'position:relative;flex:1;';
        container.appendChild(graphWrap);

        const W = graphWrap.clientWidth || container.clientWidth || 900;
        const H = graphWrap.clientHeight || container.clientHeight || 600;

        const panel = _buildPanel(graphWrap);

        // Click outside panel closes it
        graphWrap.addEventListener('click', function(e) {
            if (!e.target.closest('#arch-panel') && !e.target.closest('.node-group')) {
                _hidePanel(panel);
            }
        });

        // Loading spinner
        const loading = document.createElement('div');
        loading.style.cssText = 'position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);text-align:center;';
        loading.innerHTML = `<div style="width:40px;height:40px;border:2px solid rgba(0,229,200,0.15);border-top-color:#00e5c8;border-radius:50%;animation:arch-spin 0.8s linear infinite;margin:0 auto 12px;"></div><div style="color:#666;font-size:13px;font-family:Inter,sans-serif;">Loading architecture...</div>`;
        graphWrap.appendChild(loading);

        NexusAPI.get('/api/architecture').then(function(data) {
            graphWrap.removeChild(loading);
            _graphData = data;
            _drawGraph(graphWrap, panel, data, W, H);
        }).catch(function(err) {
            loading.innerHTML = `<div style="color:#ff4466;font-family:Inter,sans-serif;">Failed to load architecture data</div>`;
            console.error('Architecture load error:', err);
        });
    }

    function _drawGraph(container, panel, data, W, H) {
        const nodes = (data.nodes || []).map(d => Object.assign({}, d));
        const edges = (data.edges || []).map(d => Object.assign({}, d));
        const improvements = data.improvements || [];
        _cacheLocRange(nodes);

        const svg = d3.select(container).append('svg')
            .attr('width', '100%')
            .attr('height', '100%')
            .attr('viewBox', `0 0 ${W} ${H}`)
            .style('background', 'transparent');
        _svg = svg;

        _buildDefs(svg);

        // Dot grid background
        svg.append('rect').attr('width', W).attr('height', H).attr('fill', 'url(#dotgrid)');

        // Zoom group
        const zoomG = svg.append('g').attr('class', 'zoom-root');

        const zoom = d3.zoom().scaleExtent([0.3, 3]).on('zoom', (event) => {
            zoomG.attr('transform', event.transform);
        });
        svg.call(zoom);
        svg.on('dblclick.zoom', null);

        // Build edge layer
        const edgeG = zoomG.append('g').attr('class', 'edges');
        const nodeG = zoomG.append('g').attr('class', 'nodes');

        // Map node id -> index for simulation
        const nodeById = {};
        nodes.forEach(n => { nodeById[n.id] = n; });

        // Force simulation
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
                // Soft group clustering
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

        // Apply x/y hints if provided
        nodes.forEach(n => {
            if (n.x_hint != null) n.x = n.x_hint * W;
            if (n.y_hint != null) n.y = n.y_hint * H;
        });

        // Draw edges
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

        // Draw nodes
        const nodeGroup = nodeG.selectAll('.node-group')
            .data(nodes).enter().append('g')
            .attr('class', 'node-group')
            .style('cursor', 'pointer')
            .call(d3.drag()
                .on('start', (event, d) => { if (!event.active) sim.alphaTarget(0.15).restart(); d.fx = d.x; d.fy = d.y; })
                .on('drag', (event, d) => { d.fx = event.x; d.fy = event.y; })
                .on('end', (event, d) => { if (!event.active) sim.alphaTarget(0); d.fx = null; d.fy = null; })
            );

        // Outer glow ring
        nodeGroup.append('circle')
            .attr('class', 'node-glow')
            .attr('r', d => _nodeRadius(d) + 8)
            .attr('fill', 'none')
            .attr('stroke', d => _color(d))
            .attr('stroke-width', 6)
            .attr('stroke-opacity', 0)
            .attr('filter', d => `url(#glow-${d.group})`);

        // Main circle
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

        // Icon
        nodeGroup.append('text')
            .attr('class', 'node-icon')
            .attr('text-anchor', 'middle')
            .attr('dominant-baseline', 'middle')
            .attr('y', -2)
            .attr('font-size', d => Math.max(14, _nodeRadius(d) * 0.65))
            .style('user-select', 'none')
            .text(d => d.icon || '');

        // Label
        nodeGroup.append('text')
            .attr('class', 'node-label')
            .attr('text-anchor', 'middle')
            .attr('dy', d => _nodeRadius(d) + 14)
            .attr('fill', '#ccc')
            .attr('font-size', 11)
            .attr('font-family', 'Inter, sans-serif')
            .style('user-select', 'none')
            .text(d => d.label || d.id);

        // Status dot
        nodeGroup.append('circle')
            .attr('class', 'node-status')
            .attr('r', 5)
            .attr('cx', d => _nodeRadius(d) * 0.7)
            .attr('cy', d => -_nodeRadius(d) * 0.7)
            .attr('fill', d => STATUS_COLORS[d.status] || '#555')
            .attr('stroke', '#060609')
            .attr('stroke-width', 1.5);

        // Pulse animation for core
        nodeGroup.filter(d => d.id === 'core').select('.node-circle')
            .style('animation', 'arch-pulse 2.2s ease-in-out infinite');

        // Hover interactions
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
            _showPanel(panel, d, improvements);
        });

        // Simulation tick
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
