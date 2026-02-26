# NEXUS — Текущий статус

**Обновлено:** 2026-02-27

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents, 5 LLM провайдеров (11 моделей), 50+ тулов, Web UI (10 разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only.

## Статистика
- Python-файлов: ~46 | Тулов: 50+ | LLM моделей: 11 (5 провайдеров)
- SQLite таблиц: 12 | REST endpoints: 20+ | ENV: 27 | Фидов: 9

## Последние изменения (session 31)
- Architecture Graph: интерактивный D3.js граф архитектуры в Web UI
- `GET /api/architecture` — 13 нод, 20+ рёбер, динамический LOC, 34 improvement items
- `web/js/architecture.js` — force-directed граф, glassmorphism, hover/click, side panel
- Новый раздел `🔬 Архитектура` (10-я секция Web UI)
- D3.js v7 из CDN, SVG glow-фильтры, анимации, mobile breakpoint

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
