window.NexusProgress = (function() {

    async function render(container) {
        container.innerHTML = '<h2 class="section-title">🎮 Прогресс</h2><div id="progress-root" class="progress-root"><div class="loading"><span class="loading-spinner"></span></div></div>';
        var root = container.querySelector('#progress-root');

        var results = await Promise.all([
            NexusAPI.get('/api/gamification/profile').catch(function() { return null; }),
            NexusAPI.get('/api/gamification/achievements').catch(function() { return []; }),
            NexusAPI.get('/api/gamification/activity?days=30').catch(function() { return []; }),
        ]);

        var profile = results[0];
        var achievements = results[1] || [];
        var activity = results[2] || [];

        root.innerHTML = '';

        if (!profile) {
            root.innerHTML = '<div class="progress-error">Данные недоступны. Проверьте подключение.</div>';
            return;
        }

        _renderHero(root, profile);
        _renderStats(root, profile);
        _renderAchievements(root, achievements);
        _renderActivity(root, activity);
    }

    function _renderHero(root, p) {
        var progressPct = p.level_progress_pct || 0;
        var xpInLevel = p.xp - (p.prev_level_xp || 0);
        var xpNeeded = (p.next_level_xp || p.xp) - (p.prev_level_xp || 0);

        var hero = document.createElement('div');
        hero.className = 'progress-hero';

        var streakHtml = '';
        if (p.streak_current > 0) {
            streakHtml = '<div class="hero-streak"><span class="streak-fire">🔥</span><span class="streak-count">' + p.streak_current + '</span><span class="streak-label">дней подряд</span></div>';
        }

        hero.innerHTML =
            '<div class="hero-badge"><div class="hero-badge-ring"><span class="hero-level-num">' + p.level + '</span></div></div>' +
            '<div class="hero-info">' +
                '<div class="hero-level-name">' + (p.level_name || 'Уровень ' + p.level) + '</div>' +
                '<div class="hero-xp-bar-wrap">' +
                    '<div class="hero-xp-bar"><div class="hero-xp-fill" data-pct="' + progressPct + '"></div></div>' +
                    '<div class="hero-xp-text">' + xpInLevel + ' / ' + xpNeeded + ' XP</div>' +
                '</div>' +
                streakHtml +
            '</div>';

        root.appendChild(hero);

        // Animate XP bar after paint
        requestAnimationFrame(function() {
            requestAnimationFrame(function() {
                var fill = root.querySelector('.hero-xp-fill');
                if (fill) fill.style.width = progressPct + '%';
            });
        });
    }

    function _renderStats(root, p) {
        var stats = [
            { icon: '📝', value: p.total_commits || 0, label: 'Коммитов' },
            { icon: '〈/〉', value: p.total_lines || 0, label: 'Строк кода' },
            { icon: '⭐', value: p.features || 0, label: 'Фичей' },
            { icon: '🐛', value: p.bugfixes || 0, label: 'Багфиксов' },
            { icon: '🔧', value: p.refactors || 0, label: 'Рефакторов' },
            { icon: '🔥', value: p.streak_best || 0, label: 'Лучший стрик' },
        ];

        var section = document.createElement('div');
        section.className = 'progress-section';
        section.innerHTML = '<div class="progress-section-title">Статистика</div>';

        var grid = document.createElement('div');
        grid.className = 'stats-grid';

        stats.forEach(function(s) {
            var card = document.createElement('div');
            card.className = 'stat-card';
            card.innerHTML = '<div class="stat-icon">' + s.icon + '</div><div class="stat-value">' + s.value.toLocaleString('ru-RU') + '</div><div class="stat-label">' + s.label + '</div>';
            grid.appendChild(card);
        });

        section.appendChild(grid);
        root.appendChild(section);
    }

    function _renderAchievements(root, achievements) {
        if (!achievements.length) return;

        var unlocked = achievements.filter(function(a) { return a.unlocked; });
        var locked = achievements.filter(function(a) { return !a.unlocked; });

        var section = document.createElement('div');
        section.className = 'progress-section';
        section.innerHTML = '<div class="progress-section-title">Достижения <span class="achieve-count">' + unlocked.length + '/' + achievements.length + '</span></div>';

        var grid = document.createElement('div');
        grid.className = 'achievements-grid';

        function makeCard(a) {
            var card = document.createElement('div');
            card.className = 'achieve-card' + (a.unlocked ? ' unlocked' : ' locked');
            var dateHtml = a.unlocked && a.unlocked_at ? '<div class="achieve-date">' + a.unlocked_at.slice(0, 10) + '</div>' : '';
            var lockHtml = !a.unlocked ? '<div class="achieve-lock">🔒</div>' : '';
            card.innerHTML =
                '<div class="achieve-icon">' + (a.icon || '🏅') + '</div>' +
                '<div class="achieve-name">' + a.name + '</div>' +
                '<div class="achieve-desc">' + a.desc + '</div>' +
                dateHtml + lockHtml;
            return card;
        }

        unlocked.forEach(function(a) { grid.appendChild(makeCard(a)); });
        locked.forEach(function(a) { grid.appendChild(makeCard(a)); });

        section.appendChild(grid);
        root.appendChild(section);
    }

    function _renderActivity(root, activity) {
        var section = document.createElement('div');
        section.className = 'progress-section';
        section.innerHTML = '<div class="progress-section-title">Активность (30 дней)</div>';

        var heatmap = document.createElement('div');
        heatmap.className = 'activity-heatmap';

        // Build map for quick lookup
        var byDate = {};
        activity.forEach(function(d) { byDate[d.date] = d; });

        // Generate last 30 days
        var today = new Date();
        for (var i = 29; i >= 0; i--) {
            var d = new Date(today);
            d.setDate(today.getDate() - i);
            var dateStr = d.toISOString().slice(0, 10);
            var entry = byDate[dateStr] || { date: dateStr, commits: 0, xp_earned: 0 };

            var commits = entry.commits || 0;
            var intensity = commits === 0 ? 0 : commits <= 2 ? 1 : commits <= 5 ? 2 : 3;

            var cell = document.createElement('div');
            cell.className = 'activity-cell intensity-' + intensity;
            cell.title = dateStr + ': ' + commits + ' коммитов, ' + (entry.xp_earned || 0) + ' XP';
            heatmap.appendChild(cell);
        }

        section.appendChild(heatmap);
        root.appendChild(section);
    }

    return { render: render };
})();
