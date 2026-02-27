# NEXUS — Текущий статус

**Обновлено:** 2026-02-27

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents (4 персоны), 9 LLM провайдеров (~43 модели), 50+ тулов, Web UI (10+ разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only. NEXUS знает свой код и может его редактировать (edit_file + list_project + NEXUS.md injection). MCP Factory: создание кастомных MCP серверов через Web UI визард + hot-deploy + AI code generation + validation pipeline. Claude Code ecosystem: 5 hooks (syntax, ruff, Telegram, branch guard, destructive cmd gate), 3 агента (reviewer/explorer/debugger), /verify skill, 5 MCP серверов. Gamification: RPG-стиль прогресс трекинг с XP, уровнями, достижениями, стриками. Models Config UI: полноценное управление models.yaml через Web UI (4 таба: overview, providers, routing, YAML editor).

## Статистика
- Python-файлов: ~51 | Тулов: 50+ (31 native) | LLM моделей: ~43 (9 провайдеров)
- SQLite таблиц: 19 | REST endpoints: 39+ | ENV: 27 | Фидов: 9

## Последние изменения (session 40)
- Models Config UI: 4-tab page (Overview, Providers, Routing, YAML editor)
- Overview: live provider cards + all models with tier/context/capabilities badges + routing table
- Providers: accordion editor с drag-and-drop model chains, add/remove models, add/delete providers
- Routing: visual drag-and-drop priority editor (heavy/light per task type)
- YAML: syntax-highlighted editor с validation, save & reload, backup download
- Backend: +3 API endpoints (GET/PUT /api/models/config, POST /api/models/validate)
- Enhanced GET /api/models: +model_metadata, +routing_light, +chains_light
- validate_config() + save_config() в providers/loader.py
- Auto-backup (.bak) + auto-rollback при ошибке reload

## Активные TODO

### Высокий
- [ ] End-to-end тест (запуск, фиды, брифинг, mood check)

### Средний
- [ ] MCP Factory: авто-установка pip зависимостей для сгенерированных серверов
- [ ] MCP Factory: полная валидация (start server + list_tools + shutdown)
- [ ] Gamification: интеграция прогресса в утренний брифинг

### Низкий / идеи
- [ ] Models Config: autocomplete для model names при добавлении в chain
- [ ] Models Config: debounced auto-validate в YAML editor
- [ ] Gamification: max level "0/0 XP" cosmetic fix
- [ ] Gamification: регистрация других проектов через Web UI
- [ ] `openai_provider.py`: "rate" in error_str false-positive
- [ ] `router.py`: last-resort doesn't check has_tpm_budget
- [ ] `sqlite_backend.py`: connection churn (3 new per turn)
- [ ] Dual SQLite paths (db.py with lock vs sqlite_backend.py without)
- [ ] Плагинная система для тулов
- [ ] Мультиязычный системный промпт
- [ ] Web UI: cancel во время стриминга
- [ ] Web UI: deduplicate voice recording logic
- [ ] Web UI: mood check UI (сейчас только Telegram)
- [ ] Web UI: Fira Code CDN для code блоков (сейчас system fallback)
- [ ] Steam price monitor
- [ ] LLM-powered content ranking по привычкам
- [ ] Smart delivery timing по паттернам активности
