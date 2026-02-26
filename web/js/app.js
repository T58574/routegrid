window.NexusApp = (function() {
    let currentSection = 'chat';
    const sections = ['chat', 'status', 'notes', 'feeds', 'symbiont', 'memory', 'apps', 'tools', 'marketplace', 'models', 'architecture'];

    function init() {
        // Nav items
        document.querySelectorAll('.nav-item').forEach(function(item) {
            item.addEventListener('click', function(e) {
                e.preventDefault();
                navigate(this.dataset.section);
                closeSidebar();
            });
        });

        // Mode buttons
        document.querySelectorAll('.mode-btn').forEach(function(btn) {
            btn.addEventListener('click', function() {
                document.querySelectorAll('.mode-btn').forEach(function(b) { b.classList.remove('active'); });
                this.classList.add('active');
                NexusAPI.post('/api/mode', { mode: this.dataset.mode }).catch(console.error);
            });
        });

        // Toolbar tool chips — send message to chat
        document.querySelectorAll('.tool-chip').forEach(function(chip) {
            chip.addEventListener('click', function() {
                var action = this.dataset.action;
                if (action && currentSection === 'chat') {
                    NexusChat.sendQuickAction(action);
                } else if (action) {
                    navigate('chat');
                    setTimeout(function() { NexusChat.sendQuickAction(action); }, 100);
                }
            });
        });

        // Transcription tool
        _initTranscriber();

        // Volume/Media controls
        _initMediaControls();

        // Clear context button
        document.getElementById('clear-context-btn').addEventListener('click', function() {
            NexusAPI.post('/api/clear').then(function() {
                NexusChat.clearChat();
            }).catch(console.error);
        });

        // Mobile menu
        document.getElementById('menu-toggle').addEventListener('click', toggleSidebar);
        document.getElementById('sidebar-overlay').addEventListener('click', closeSidebar);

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
            onDone: function() { NexusChat.onDone(); },
            onError: function(err) { NexusChat.onError(err); },
            onPlan: function(data) { NexusChat.onPlan(data); },
            onPlanStep: function(data) { NexusChat.onPlanStep(data); },
            onPlanComplete: function(data) { NexusChat.onPlanComplete(data); },
            onParallelPlan: function(data) { NexusChat.onParallelPlan(data); },
            onParallelPlanComplete: function(data) { NexusChat.onParallelPlanComplete(data); },
            onSubagentEvent: function(data) { NexusChat.onSubagentEvent(data); },
        });

        // Notification toasts
        NexusAPI.onNotification(function(text) {
            _showToast(text);
            if (currentSection === 'chat') NexusChat.onNotification(text);
        });

        // Restore active mode from server
        NexusAPI.get('/api/mode').then(function(data) {
            if (data && data.mode) {
                document.querySelectorAll('.mode-btn').forEach(function(b) { b.classList.remove('active'); });
                var activeBtn = document.querySelector('.mode-btn[data-mode="' + data.mode + '"]');
                if (activeBtn) activeBtn.classList.add('active');
            }
        }).catch(console.error);

        // Hash routing
        window.addEventListener('hashchange', function() {
            var hash = location.hash.slice(1) || 'chat';
            if (sections.includes(hash) && hash !== currentSection) navigate(hash);
        });

        // Initial navigation
        var hash = location.hash.slice(1) || 'chat';
        navigate(sections.includes(hash) ? hash : 'chat');
    }

    function navigate(section) {
        if (!sections.includes(section)) return;
        currentSection = section;
        location.hash = '#' + section;

        // Update nav
        document.querySelectorAll('.nav-item').forEach(function(item) {
            item.classList.toggle('active', item.dataset.section === section);
        });

        // Render section
        var content = document.getElementById('content');
        content.innerHTML = '';

        switch (section) {
            case 'chat': NexusChat.render(content); break;
            case 'status': NexusDashboard.renderStatus(content); break;
            case 'notes': NexusDashboard.renderNotes(content); break;
            case 'feeds': NexusDashboard.renderFeeds(content); break;
            case 'symbiont': NexusDashboard.renderSymbiont(content); break;
            case 'memory': NexusDashboard.renderMemory(content); break;
            case 'apps': NexusDashboard.renderApps(content); break;
            case 'tools': NexusDashboard.renderTools(content); break;
            case 'marketplace': NexusMarketplace.render(content); break;
            case 'models': NexusDashboard.renderModels(content); break;
            case 'architecture': NexusArchitecture.render(content); break;
        }
    }

    function toggleSidebar() {
        document.getElementById('sidebar').classList.toggle('open');
        document.getElementById('sidebar-overlay').classList.toggle('visible');
    }

    function closeSidebar() {
        document.getElementById('sidebar').classList.remove('open');
        document.getElementById('sidebar-overlay').classList.remove('visible');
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

        // Load STT providers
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

                // UI: recording
                statusEl.className = 'transcribe-status is-recording';
                statusEl.querySelector('.text-muted').textContent = 'Идёт запись...';
                recordBtn.classList.add('is-recording');
                recordLabel.textContent = 'Остановить запись';
                openBtn.classList.add('recording');
            }).catch(function(err) {
                console.error('Mic access denied:', err);
                statusEl.querySelector('.text-muted').textContent = 'Нет доступа к микрофону';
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
            // UI: transcribing
            statusEl.className = 'transcribe-status is-transcribing';
            statusEl.querySelector('.text-muted').textContent = 'Распознаю речь...';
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
                        statusEl.querySelector('.text-muted').textContent = 'Не удалось распознать речь';
                        recordBtn.disabled = false;
                        recordBtn.className = 'transcribe-record-btn';
                        recordLabel.textContent = 'Попробовать снова';
                    }
                })
                .catch(function(err) {
                    console.error('Transcription error:', err);
                    statusEl.className = 'transcribe-status';
                    statusEl.querySelector('.text-muted').textContent = 'Ошибка распознавания';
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

        // Load initial volume
        NexusAPI.get('/api/volume').then(function(data) {
            slider.value = data.level;
            _muted = data.muted;
            _updateMuteIcon();
        }).catch(function() {});

        // Volume slider
        slider.addEventListener('input', function() {
            if (_debounce) clearTimeout(_debounce);
            _debounce = setTimeout(function() {
                NexusAPI.post('/api/volume', { level: parseInt(slider.value) }).catch(console.error);
            }, 150);
        });

        // Mute toggle
        muteBtn.addEventListener('click', function() {
            _muted = !_muted;
            NexusAPI.post('/api/volume', { muted: _muted }).then(function() {
                _updateMuteIcon();
            }).catch(console.error);
        });

        // Media buttons
        mediaBtns.forEach(function(btn) {
            btn.addEventListener('click', function() {
                var action = this.dataset.media;
                NexusAPI.post('/api/media', { action: action }).catch(console.error);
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

    document.addEventListener('DOMContentLoaded', init);

    return { navigate, currentSection: function() { return currentSection; } };
})();
