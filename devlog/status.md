# NEXUS — Текущий статус

**Обновлено:** 2026-02-27

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents (4 персоны), 9 LLM провайдеров (~35 моделей), 50+ тулов, Web UI (10+ разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only. NEXUS знает свой код и может его редактировать (edit_file + list_project + NEXUS.md injection). MCP Factory: создание кастомных MCP серверов через Web UI визард + hot-deploy без рестарта.

## Статистика
- Python-файлов: ~49 | Тулов: 50+ (31 native) | LLM моделей: ~35 (9 провайдеров)
- SQLite таблиц: 15 | REST endpoints: 28+ | ENV: 27 | Фидов: 9

## Последние изменения (session 36)
- MCP Factory: mcp_factory/ модуль — scaffold + deploy + remove кастомных MCP серверов
- LLM tool `mcp_factory` (create, list, deploy, remove) + tool group "factory"
- Web UI визард: 3 шага (имя/описание → инструменты с шаблонами → ревью)
- Код-редактор в модалке, "Мои серверы" с DRAFT/LIVE бейджами
- 6 REST endpoints: /api/mcp/factory/*
- Hot-deploy через MCPManager.install_server() без рестарта

## Активные TODO

### Высокий
- [ ] End-to-end тест (запуск, фиды, брифинг, mood check)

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
