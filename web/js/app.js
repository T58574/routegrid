window.NexusApp = (function() {
    let currentSection = 'home';
    const sections = ['home', 'chat', 'sessions', 'graph', 'status', 'notes', 'reminders', 'feeds', 'symbiont', 'memory', 'apps', 'tools', 'macros', 'marketplace', 'models', 'prompts', 'architecture', 'mood', 'habit-rules', 'progress', 'hooks', 'pipelines', 'claude-settings', 'soul', 'logs'];
    function init() {
        // Footer nav tabs
        document.querySelectorAll('.footer-tab').forEach(function(tab) {
            tab.addEventListener('click', function(e) {
                e.preventDefault();
                navigate(this.dataset.section);
            });
        });

        // Logo click → home
        document.getElementById('logo-home').addEventListener('click', function() {
            navigate('home');
        });
        document.getElementById('logo-home').style.cursor = 'pointer';

        // More panel
        _initMorePanel();

        // Transcription tool
        _initTranscriber();

        // Volume/Media controls
        _initMediaControls();

        // Timeline button
        document.getElementById('timeline-btn').addEventListener('click', function() {
            NexusTimeline.toggle();
        });

        // Clear context button
        document.getElementById('clear-context-btn').addEventListener('click', function() {
            NexusAPI.post('/api/clear').then(function() {
                NexusChat.clearChat();
            }).catch(function(err) {
                console.error(err);
                _showToast('Не удалось очистить контекст');
            });
        });

        // Connection indicator
        var dot = document.getElementById('connection-dot');
        NexusAPI.onConnectionChange(function(isConnected) {
            dot.className = 'conn-dot ' + (isConnected ? 'connected' : 'disconnected');
            dot.title = isConnected ? 'Connected' : 'Disconnected';
        });

        // Connect WebSocket
        NexusAPI.connectChat({
            onChunk: function(chunk) { NexusChat.onChunk(chunk); },
            onTool: function(tool) { NexusChat.onTool(tool); },
            onClaudeTool: function(tool) { NexusChat.onClaudeTool(tool); },
            onDone: function(data) { NexusChat.onDone(data); },
            onSessionNamed: function(data) { NexusChat.onSessionNamed(data); },
            onError: function(err) { NexusChat.onError(err); },
            onPlan: function(data) { NexusChat.onPlan(data); },
            onPlanStep: function(data) { NexusChat.onPlanStep(data); },
            onPlanComplete: function(data) { NexusChat.onPlanComplete(data); },
            onParallelPlan: function(data) { NexusChat.onParallelPlan(data); },
            onParallelPlanComplete: function(data) { NexusChat.onParallelPlanComplete(data); },
            onSubagentEvent: function(data) { NexusChat.onSubagentEvent(data); },
            onToolDone: function(data) { NexusChat.onToolDone(data); },
            onToolResult: function(data) { NexusChat.onToolResult(data); },
        onBudgetAlert: function(data) { NexusBudget.onBudgetAlert(data); },
        onDashboardUpdate: function(section, data) { NexusDashboard.handleDashboardUpdate(section, data); },
            onActivityLog: function(data) { if (window.NexusActivityLog) NexusActivityLog.addEntry(data); },
            onHealthAlert: function(data) { if (window.NexusActivityLog) NexusActivityLog.showHealthAlert(data); },
        });

        // Notification toasts
        NexusAPI.onNotification(function(text) {
            _showToast(text);
            if (currentSection === 'chat') NexusChat.onNotification(text);
        });

        // Health check on startup
        NexusAPI.get('/api/health-check').then(function(data) {
            if (data && data.providers) {
                var hasFailures = Object.values(data.providers).some(function(p) { return !p.ok; });
                if (hasFailures && window.NexusActivityLog) NexusActivityLog.showHealthAlert(data);
            }
        }).catch(function() {});

        // Budget widget
        NexusBudget.init();

        // Proactive copilot suggestions + quick actions
        if (window.NexusCopilot) {
            NexusCopilot.initProactive(function(msg) {
                if (currentSection !== 'chat') navigate('chat');
                setTimeout(function() { NexusChat.sendQuickAction(msg); }, 150);
            });
        }

        // Hash routing
        window.addEventListener('hashchange', function() {
            var hash = location.hash.slice(1) || 'home';
            if (sections.includes(hash) && hash !== currentSection) navigate(hash);
        });

        // Header time
        _updateHeaderTime();
        setInterval(_updateHeaderTime, 60000);

        // Header weather
        setTimeout(_updateHeaderWeather, 3000);
        setInterval(_updateHeaderWeather, 30 * 60 * 1000);

        // Header mode badge
        _updateHeaderMode();

        // Initial navigation
        var hash = location.hash.slice(1) || 'home';
        navigate(sections.includes(hash) ? hash : 'home');

        // Daily briefing (async, non-blocking)
        _fetchBriefing();
    }

    function navigate(section) {
        if (!sections.includes(section)) return;
        currentSection = section;
        location.hash = '#' + section;

        // Update footer tabs
        document.querySelectorAll('.footer-tab').forEach(function(tab) {
            tab.classList.toggle('active', tab.dataset.section === section);
        });

        // Close more panel
        _closeMorePanel();

        // Render section
        var content = document.getElementById('content');
        content.innerHTML = '';

        switch (section) {
            case 'home':         NexusDashboard.renderHome(content); break;
            case 'chat':         NexusChat.render(content); break;
            case 'sessions':     NexusSessions.render(content); break;
            case 'graph':        NexusGraph.render(content); break;
            case 'status':       NexusDashboard.renderStatus(content); break;
            case 'notes':        NexusDashboard.renderNotes(content); break;
            case 'reminders':    NexusReminders.render(content); break;
            case 'feeds':        NexusDashboard.renderFeeds(content); break;
            case 'symbiont':     NexusDashboard.renderSymbiont(content); break;
            case 'memory':       NexusDashboard.renderMemory(content); break;
            case 'apps':         NexusDashboard.renderApps(content); break;
            case 'tools':        NexusDashboard.renderTools(content); break;
            case 'macros':       NexusMacros.render(content); break;
            case 'marketplace':  NexusMarketplace.render(content); break;
            case 'models':       NexusModels.render(content); break;
            case 'prompts':      NexusPrompts.render(content); break;
            case 'architecture': NexusArchitecture.render(content); break;
            case 'mood':         NexusDashboard.renderMood(content); break;
            case 'habit-rules':  NexusDashboard.renderHabitRules(content); break;
            case 'progress':     NexusProgress.render(content); break;
            case 'hooks':        NexusDashboard.renderHooks(content); break;
            case 'pipelines':    NexusDashboard.renderPipelines(content); break;
            case 'claude-settings': NexusClaudeSettings.render(content); break;
            case 'soul':            NexusSoul.render(content); break;
            case 'logs':            _renderLogsSection(content); break;
        }
    }

    function _renderLogsSection(content) {
        if (!window.NexusLogs || typeof NexusLogs.render !== 'function' || typeof NexusLogs.init !== 'function') {
            content.innerHTML =
                '<div class="logs-page">' +
                    '<div class="logs-empty">Модуль логов не загружен. Обновите страницу.</div>' +
                '</div>';
            _showToast('Модуль логов не загружен');
            return;
        }
        try {
            NexusLogs.injectStyles();
            content.innerHTML = NexusLogs.render();
            NexusLogs.init();
        } catch (err) {
            console.error('Failed to render logs section:', err);
            content.innerHTML =
                '<div class="logs-page">' +
                    '<div class="logs-empty">Не удалось отрисовать страницу логов: ' + (err && err.message ? err.message : 'unknown error') + '</div>' +
                '</div>';
            _showToast('Ошибка рендера страницы логов');
        }
    }

    // ── Header info ───────────────────────────────────────────────
    function _updateHeaderTime() {
        var el = document.getElementById('header-time');
        if (el) el.textContent = new Date().toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
    }

    function _updateHeaderWeather() {
        NexusAPI.get('/api/weather').then(function(data) {
            var el = document.getElementById('header-weather');
            if (!el) return;
            var emoji = window.NexusWeather ? NexusWeather.emoji(data.weather_code) : '🌡️';
            el.innerHTML = '<span class="weather-emoji">' + emoji + '</span><span class="weather-temp">' + data.temp_c + '°</span>';
        }).catch(function() { /* expected: weather API unavailable or no key configured */ });
    }

    function _updateHeaderMode() {
        NexusAPI.get('/api/mode').then(function(data) {
            if (data && data.mode) {
                var badge = document.getElementById('header-mode');
                if (badge) badge.textContent = data.mode.charAt(0).toUpperCase() + data.mode.slice(1);
            }
        }).catch(function() { /* expected: mode endpoint unavailable on startup */ });
    }

    // ── More panel ────────────────────────────────────────────────
    function _initMorePanel() {
        var toggle = document.getElementById('more-panel-toggle');
        var overlay = document.getElementById('more-panel-overlay');

        toggle.addEventListener('click', function(e) {
            e.preventDefault();
            if (overlay.classList.contains('hidden')) {
                overlay.classList.remove('hidden');
                requestAnimationFrame(function() {
                    overlay.classList.add('visible');
                });
                toggle.classList.add('panel-open');
            } else {
                _closeMorePanel();
            }
        });

        overlay.addEventListener('click', function(e) {
            if (e.target === overlay) _closeMorePanel();
        });

        // Mode buttons
        document.querySelectorAll('.mode-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                document.querySelectorAll('.mode-btn').forEach(function(b) { b.classList.remove('active'); });
                this.classList.add('active');
                var mode = this.dataset.mode;
                NexusAPI.post('/api/mode', { mode: mode }).catch(function(err) {
                    console.error(err);
                    _showToast('Не удалось сменить режим');
                });
                var badge = document.getElementById('header-mode');
                if (badge) badge.textContent = mode.charAt(0).toUpperCase() + mode.slice(1);
            });
        });

        // Restore active mode
        NexusAPI.get('/api/mode').then(function(data) {
            if (data && data.mode) {
                document.querySelectorAll('.mode-btn').forEach(function(b) { b.classList.remove('active'); });
                var activeBtn = document.querySelector('.mode-btn[data-mode="' + data.mode + '"]');
                if (activeBtn) activeBtn.classList.add('active');
                var badge = document.getElementById('header-mode');
                if (badge) badge.textContent = data.mode.charAt(0).toUpperCase() + data.mode.slice(1);
            }
        }).catch(console.error);

        // Navigation items
        document.querySelectorAll('.more-item').forEach(function(link) {
            link.addEventListener('click', function(e) {
                e.preventDefault();
                var section = this.dataset.section;
                _closeMorePanel();
                navigate(section);
            });
        });
    }

    function _closeMorePanel() {
        var overlay = document.getElementById('more-panel-overlay');
        var toggle = document.getElementById('more-panel-toggle');
        if (overlay) {
            overlay.classList.remove('visible');
            if (toggle) toggle.classList.remove('panel-open');
            setTimeout(function() { overlay.classList.add('hidden'); }, 300);
        }
    }

    // ── Transcription tool ─────────────────────────────────────────
    var _tRecorder = null;
    var _tChunks = [];
    var _tRecording = false;
    var _tLastText = '';

    function _initTranscriber() {
        var openBtn = document.getElementById('transcribe-btn');
        var modal = document.getElementById('transcribe-modal');
        var closeBtn = document.getElementById('transcribe-modal-close');
        var recordBtn = document.getElementById('transcribe-record-btn');
        var recordLabel = document.getElementById('transcribe-record-label');
        var statusEl = document.getElementById('transcribe-status');
        var resultEl = document.getElementById('transcribe-result');
        var textEl = document.getElementById('transcribe-text');
        var copyBtn = document.getElementById('transcribe-copy');
        var sendBtn = document.getElementById('transcribe-send');
        var retryBtn = document.getElementById('transcribe-retry');
        var providerRow = document.getElementById('stt-provider-row');
        var providerBtns = document.getElementById('stt-provider-buttons');

        function _loadProviders() {
            NexusAPI.get('/api/stt/provider').then(function(data) {
                providerBtns.innerHTML = '';
                if (data.available.length < 2) {
                    providerRow.style.display = 'none';
                    return;
                }
                providerRow.style.display = '';
                data.available.forEach(function(name) {
                    var btn = document.createElement('button');
                    btn.className = 'stt-provider-btn' + (name === data.provider ? ' active' : '');
                    btn.textContent = name === 'groq' ? 'Groq Whisper' : name === 'speechmatics' ? 'Speechmatics' : name;
                    btn.addEventListener('click', function() {
                        NexusAPI.post('/api/stt/provider', { provider: name }).then(function() {
                            providerBtns.querySelectorAll('.stt-provider-btn').forEach(function(b) { b.classList.remove('active'); });
                            btn.classList.add('active');
                        }).catch(console.error);
                    });
                    providerBtns.appendChild(btn);
                });
            }).catch(function() {
                providerRow.style.display = 'none';
            });
        }

        openBtn.addEventListener('click', function() {
            _loadProviders();
            modal.classList.remove('hidden');
            _tResetUI();
        });

        closeBtn.addEventListener('click', function() {
            _tStopIfRecording();
            modal.classList.add('hidden');
        });

        modal.addEventListener('click', function(e) {
            if (e.target === modal) {
                _tStopIfRecording();
                modal.classList.add('hidden');
            }
        });

        recordBtn.addEventListener('click', function() {
            if (_tRecording) {
                _tStopRecord();
            } else {
                _tStartRecord();
            }
        });

        copyBtn.addEventListener('click', function() {
            navigator.clipboard.writeText(_tLastText).then(function() {
                copyBtn.classList.add('copied');
                copyBtn.querySelector('span') || copyBtn.append('');
                var orig = copyBtn.innerHTML;
                copyBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"/></svg> Скопировано';
                setTimeout(function() {
                    copyBtn.innerHTML = orig;
                    copyBtn.classList.remove('copied');
                }, 1500);
            });
        });

        sendBtn.addEventListener('click', function() {
            if (_tLastText) {
                modal.classList.add('hidden');
                if (currentSection !== 'chat') navigate('chat');
                setTimeout(function() { NexusChat.sendQuickAction(_tLastText); }, 100);
            }
        });

        retryBtn.addEventListener('click', function() {
            _tResetUI();
        });

        function _tResetUI() {
            statusEl.className = 'transcribe-status';
            statusEl.classList.remove('hidden');
            statusEl.innerHTML = '<div class="transcribe-ready">' +
                '<div class="transcribe-icon-ring"><svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg></div>' +
                '<p class="text-muted">Нажми для записи</p></div>';
            resultEl.classList.add('hidden');
            textEl.textContent = '';
            recordBtn.className = 'transcribe-record-btn';
            recordBtn.disabled = false;
            recordLabel.textContent = 'Начать запись';
            _tLastText = '';
        }

        function _tStartRecord() {
            navigator.mediaDevices.getUserMedia({ audio: true }).then(function(stream) {
                _tChunks = [];
                var mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm';
                _tRecorder = new MediaRecorder(stream, { mimeType: mime });

                _tRecorder.addEventListener('dataavailable', function(e) {
                    if (e.data.size > 0) _tChunks.push(e.data);
                });

                _tRecorder.addEventListener('stop', function() {
                    stream.getTracks().forEach(function(t) { t.stop(); });
                    if (_tChunks.length === 0) return;
                    var blob = new Blob(_tChunks, { type: mime });
                    _tTranscribe(blob);
                });

                _tRecorder.start();
                _tRecording = true;

                statusEl.className = 'transcribe-status is-recording';
                var _el1 = statusEl.querySelector('.text-muted');
                if (_el1) _el1.textContent = 'Идёт запись...';
                recordBtn.classList.add('is-recording');
                recordLabel.textContent = 'Остановить запись';
                openBtn.classList.add('recording');
            }).catch(function(err) {
                console.error('Mic access denied:', err);
                var _el2 = statusEl.querySelector('.text-muted');
                if (_el2) _el2.textContent = 'Нет доступа к микрофону';
            });
        }

        function _tStopRecord() {
            if (_tRecorder && _tRecorder.state !== 'inactive') {
                _tRecorder.stop();
            }
            _tRecording = false;
            recordBtn.classList.remove('is-recording');
            openBtn.classList.remove('recording');
        }

        function _tStopIfRecording() {
            if (_tRecording) _tStopRecord();
        }

        function _tTranscribe(blob) {
            statusEl.className = 'transcribe-status is-transcribing';
            var _el3 = statusEl.querySelector('.text-muted');
            if (_el3) _el3.textContent = 'Распознаю речь...';
            recordBtn.disabled = true;
            recordLabel.textContent = 'Распознаю...';

            var formData = new FormData();
            formData.append('file', blob, 'voice.webm');

            NexusAPI.postForm('/api/voice', formData)
                .then(function(data) {
                    _tLastText = (data.text || '').trim();
                    if (_tLastText) {
                        statusEl.classList.add('hidden');
                        resultEl.classList.remove('hidden');
                        textEl.textContent = _tLastText;
                        recordBtn.disabled = false;
                        recordBtn.className = 'transcribe-record-btn';
                        recordLabel.textContent = 'Записать ещё';
                    } else {
                        statusEl.className = 'transcribe-status';
                        var _el4 = statusEl.querySelector('.text-muted');
                        if (_el4) _el4.textContent = 'Не удалось распознать речь';
                        recordBtn.disabled = false;
                        recordBtn.className = 'transcribe-record-btn';
                        recordLabel.textContent = 'Попробовать снова';
                    }
                })
                .catch(function(err) {
                    console.error('Transcription error:', err);
                    statusEl.className = 'transcribe-status';
                    var _el5 = statusEl.querySelector('.text-muted');
                    if (_el5) _el5.textContent = 'Ошибка распознавания';
                    recordBtn.disabled = false;
                    recordBtn.className = 'transcribe-record-btn';
                    recordLabel.textContent = 'Попробовать снова';
                });
        }
    }

    // ── Volume / Media controls ──────────────────────────────────────
    function _initMediaControls() {
        var slider = document.getElementById('volume-slider');
        var muteBtn = document.getElementById('mute-toggle');
        var mediaBtns = document.querySelectorAll('.media-btn[data-media]');
        var _muted = false;
        var _debounce = null;

        NexusAPI.get('/api/volume').then(function(data) {
            slider.value = data.level;
            _muted = data.muted;
            _updateMuteIcon();
        }).catch(function() { /* expected: volume API unavailable, slider stays at default */ });

        slider.addEventListener('input', function() {
            if (_debounce) clearTimeout(_debounce);
            _debounce = setTimeout(function() {
                NexusAPI.post('/api/volume', { level: parseInt(slider.value) }).catch(console.error);
            }, 150);
        });

        muteBtn.addEventListener('click', function() {
            _muted = !_muted;
            NexusAPI.post('/api/volume', { muted: _muted }).then(function() {
                _updateMuteIcon();
            }).catch(function(err) {
                console.error(err);
                _muted = !_muted; // revert optimistic update
                _showToast('Не удалось изменить звук');
            });
        });

        mediaBtns.forEach(function(btn) {
            btn.addEventListener('click', function() {
                var action = this.dataset.media;
                NexusAPI.post('/api/media', { action: action }).catch(function(err) {
                    console.error(err);
                    _showToast('Не удалось выполнить медиа-действие');
                });
            });
        });

        function _updateMuteIcon() {
            if (_muted) {
                muteBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>';
                muteBtn.classList.add('muted');
            } else {
                muteBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"/></svg>';
                muteBtn.classList.remove('muted');
            }
        }
    }

    // ── Notification toasts ────────────────────────────────────────
    function _showToast(text) {
        var container = document.getElementById('toast-container');
        if (!container) {
            container = document.createElement('div');
            container.id = 'toast-container';
            document.body.appendChild(container);
        }
        var toast = document.createElement('div');
        toast.className = 'notification-toast';
        toast.textContent = text;
        toast.addEventListener('click', function() { _dismissToast(toast); });
        container.appendChild(toast);
        requestAnimationFrame(function() { toast.classList.add('visible'); });
        setTimeout(function() { _dismissToast(toast); }, 8000);
    }

    function _dismissToast(toast) {
        toast.classList.remove('visible');
        toast.classList.add('hiding');
        setTimeout(function() { if (toast.parentNode) toast.parentNode.removeChild(toast); }, 300);
    }

    // ── Daily briefing ──────────────────────────────────────────
    function _fetchBriefing() {
        NexusAPI.get('/api/briefing').then(function(data) {
            if (data && data.show && data.text) {
                _showBriefingModal(data.text);
            }
        }).catch(function(err) {
            console.error('Briefing fetch failed:', err);
        });
    }

    function _showBriefingModal(text) {
        var hour = new Date().getHours();
        var icon = (hour >= 6 && hour < 18) ? '\u2600\uFE0F' : '\uD83C\uDF19';
        var greeting = (hour >= 6 && hour < 12) ? 'Доброе утро' : (hour >= 12 && hour < 18) ? 'Добрый день' : 'Добрый вечер';

        var overlay = document.createElement('div');
        overlay.className = 'briefing-overlay';
        overlay.innerHTML =
            '<div class="briefing-card">' +
                '<div class="briefing-header">' +
                    '<span class="briefing-icon">' + icon + '</span>' +
                    '<span class="briefing-greeting">' + greeting + '</span>' +
                    '<button class="briefing-close">&times;</button>' +
                '</div>' +
                '<div class="briefing-body"></div>' +
                '<div class="briefing-actions">' +
                    '<button class="briefing-btn briefing-btn-discuss">Обсудить с Нексусом</button>' +
                    '<button class="briefing-btn briefing-btn-close">Закрыть</button>' +
                '</div>' +
            '</div>';

        // Render markdown safely
        var bodyEl = overlay.querySelector('.briefing-body');
        if (typeof marked !== 'undefined' && typeof DOMPurify !== 'undefined') {
            bodyEl.innerHTML = DOMPurify.sanitize(marked.parse(text));
        } else {
            bodyEl.textContent = text;
        }

        document.body.appendChild(overlay);

        // Animate in
        requestAnimationFrame(function() { overlay.classList.add('visible'); });

        function dismiss() {
            overlay.classList.remove('visible');
            overlay.classList.add('hiding');
            NexusAPI.post('/api/briefing/dismiss').catch(function() { /* expected: fire-and-forget dismiss */ });
            setTimeout(function() { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); }, 300);
        }

        overlay.querySelector('.briefing-close').addEventListener('click', dismiss);
        overlay.querySelector('.briefing-btn-close').addEventListener('click', dismiss);
        overlay.addEventListener('click', function(e) {
            if (e.target === overlay) dismiss();
        });

        overlay.querySelector('.briefing-btn-discuss').addEventListener('click', function() {
            var context = text;
            overlay.classList.remove('visible');
            overlay.classList.add('hiding');
            NexusAPI.post('/api/briefing/dismiss').catch(function() { /* expected: fire-and-forget dismiss */ });
            setTimeout(function() {
                if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
                if (currentSection !== 'chat') navigate('chat');
                setTimeout(function() {
                    NexusChat.sendQuickAction('Вот мой утренний брифинг, давай обсудим:\n\n' + context);
                }, 150);
            }, 300);
        });

        // Escape key
        function onKey(e) {
            if (e.key === 'Escape') {
                dismiss();
                document.removeEventListener('keydown', onKey);
            }
        }
        document.addEventListener('keydown', onKey);
    }

    // ── Global Escape handler for overlays ───────────────────────
    document.addEventListener('keydown', function(e) {
        if (e.key !== 'Escape') return;
        // Timeline overlay
        if (window.NexusTimeline) NexusTimeline.close();
        // More panel
        _closeMorePanel();
    });

    document.addEventListener('DOMContentLoaded', init);

    return { navigate: navigate, currentSection: function() { return currentSection; }, showToast: _showToast };
})();
