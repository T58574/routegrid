# NEXUS — Текущий статус

**Обновлено:** 2026-02-27

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents (4 персоны), 9 LLM провайдеров (~35 моделей), 50+ тулов, Web UI (10+ разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only. NEXUS знает свой код и может его редактировать (edit_file + list_project + NEXUS.md injection). MCP Factory: создание кастомных MCP серверов через Web UI визард + hot-deploy + AI code generation + validation pipeline. Claude Code ecosystem: 5 hooks (syntax, ruff, Telegram, branch guard, destructive cmd gate), 3 агента (reviewer/explorer/debugger), /verify skill, 5 MCP серверов. Gamification: RPG-стиль прогресс трекинг с XP, уровнями, достижениями, стриками.

## Статистика
- Python-файлов: ~51 | Тулов: 50+ (31 native) | LLM моделей: ~35 (9 провайдеров)
- SQLite таблиц: 19 | REST endpoints: 36+ | ENV: 27 | Фидов: 9

## Последние изменения (session 39)
- Gamification: GamificationEngine (git scan, XP, 15 уровней, 14 достижений, streaks)
- Web UI: RPG дашборд "Прогресс" (gold XP bar, level badge, achievements, activity heatmap)
- DB: +4 таблицы (gam_projects, gam_profile, gam_events, gam_achievements)
- web_server: +6 endpoints (/api/gamification/*)
- main.py: auto-register nexus + scheduler scan каждые 30 мин
- Encoding fix для git output на Windows (UTF-8/cp1251 fallback)

## Активные TODO

### Высокий
- [ ] End-to-end тест (запуск, фиды, брифинг, mood check)

### Средний
- [ ] MCP Factory: авто-установка pip зависимостей для сгенерированных серверов
- [ ] MCP Factory: полная валидация (start server + list_tools + shutdown)
- [ ] Gamification: интеграция прогресса в утренний брифинг

### Низкий / идеи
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
