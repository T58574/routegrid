# NEXUS — Текущий статус

**Обновлено:** 2026-02-27

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents (4 персоны), 9 LLM провайдеров (~35 моделей), 50+ тулов, Web UI (10+ разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only. NEXUS знает свой код и может его редактировать (edit_file + list_project + NEXUS.md injection). MCP Factory: создание кастомных MCP серверов через Web UI визард + hot-deploy + AI code generation + validation pipeline. Claude Code ecosystem: 5 hooks (syntax, ruff, Telegram, branch guard, destructive cmd gate), 3 агента (reviewer/explorer/debugger), /verify skill, 5 MCP серверов.

## Статистика
- Python-файлов: ~49 | Тулов: 50+ (31 native) | LLM моделей: ~35 (9 провайдеров)
- SQLite таблиц: 15 | REST endpoints: 30+ | ENV: 27 | Фидов: 9

## Последние изменения (session 38)
- MCP Factory: LLM code generation (AI пишет реализацию вместо заглушек), validation pipeline (syntax + import check), hot-redeploy
- Web UI: AI toggle в визарде, кнопки "Проверить" и "Переподключить" на карточках серверов
- factory_tools: +2 действия (validate, redeploy), create_server→async
- web_server: +2 endpoints (validate, redeploy), create endpoint с use_llm
- main.py: wiring set_router_ref для LLM генерации

## Активные TODO

### Высокий
- [ ] End-to-end тест (запуск, фиды, брифинг, mood check)

### Средний
- [ ] MCP Factory: авто-установка pip зависимостей для сгенерированных серверов
- [ ] MCP Factory: полная валидация (start server + list_tools + shutdown)

### Низкий / идеи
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
- [ ] Web UI: subtle noise texture (SVG data URI)
- [ ] Steam price monitor
- [ ] LLM-powered content ranking по привычкам
- [ ] Smart delivery timing по паттернам активности
