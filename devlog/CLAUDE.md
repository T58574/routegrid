# DevLog — Структура

Логи разработки NEXUS. Один файл = одна сессия.

## Формат имени файла
`session-NN-<краткое-описание>.md`

## Структура сессии
```
# Session N — YYYY-MM-DD — Заголовок

## Что сделано
FEAT/FIX/REFACTOR записи с файлами и деталями

## Новые файлы
Список созданных файлов

## Изменённые файлы
Список модифицированных файлов

## Конфиг (если менялся)
Новые env-переменные

## Известные проблемы / TODO
Что осталось
```

## Файлы

### Архив (session 01–18)
Фундамент проекта: init, провайдеры, тулы, scheduler, rate limits, config-driven модели, quirks, auto-continue, critical fixes (phases 1-2), symbiont (phase 3), token optimization, content platform (phase 4), interactive guide, Web UI + security review, Open-Meteo weather.

### Актуальные (session 19–28)
- `session-19` — Миграция Telegram → Web UI: NotificationService, 13 endpoints, alert-only bot
- `session-20` — CLI: Rich-based логи, баннер, startup display, interactive setup
- `session-21` — Фикс Anthropic setup: удаление OAuth, API key only
- `session-22` — TTS: ElevenLabs + edge-tts. HabitTracker: suggest_automation
- `session-23` — Voice UI: waveform, error handling, TTS playback
- `session-24` — Router & Orchestrator: parallel tools, health tracking, session stats
- `session-25` — Voice bugfixes: CSP, mic race condition, TTS errors
- `session-26` — Multi-step planning: AgentPlanner, plan-execute-verify
- `session-27` — Self-correction + retry, страница Инструменты
- `session-28` — Glassmorphism redesign: CSS variables, backdrop-filter, glow
- `session-29` — Sub-agent parallel execution: SubAgent/Coordinator, parallel plans, Web UI lanes
- `session-30` — MCP Client review + bugfixes: 11 fixes (4 critical, 7 important), XSS, httpx leak, import crash
- `session-31` — Architecture Graph: D3.js интерактивный граф архитектуры в Web UI, 13 нод, 20+ рёбер, improvements
- `session-32` — Token Budget Tracking: token_usage + budget_limits таблицы, memory/budget.py, /api/budget/*, бэкграунд монитор, budget.js виджет+модал
- `session-33` — Knowledge Graph: entity_links таблица, graph_builder.py, /api/graph, D3 force-directed граф (3 типа узлов), таб "Граф" в Web UI
- `session-34` — Suggestion Chips + Architecture Discussion: "Что это?" на 5 вкладках (граф, архитектура, память, фиды, инструменты), интерактивное обсуждение компонентов архитектуры с Нексусом
- `session-35` — Code-Aware Self-Modifying: edit_file + list_project тулы, NEXUS.md injection в промпт, sub-agent персоны (researcher/executor/verifier), /api/nexus-md/refresh
- `session-36` — MCP Factory: кастомные MCP серверы — scaffold + hot-deploy + Web UI визард (3 шага) + код-редактор + LLM tool
- `session-37` — Claude Code Ecosystem: hooks (syntax check, ruff format, Telegram, branch guard, destructive cmd gate), 3 агента (reviewer/explorer/debugger), /verify skill, 3 MCP сервера, session scripts
- `session-38` — MCP Factory Enhancement: LLM code generation (вместо заглушек), validate pipeline (syntax+import check), hot-redeploy, AI toggle в Web UI визарде, 2 новых REST endpoints, 2 новых tool actions
- `session-39` — Gamification System: GamificationEngine (git scan, XP, 15 уровней, 14 достижений, streaks), RPG Web UI дашборд (gold XP bar, level badge, achievements, activity heatmap), 4 DB таблицы, 6 REST endpoints, scheduler auto-scan
- `session-40` — Models Config UI: полноценная страница управления models.yaml (4 таба: overview с live status, providers accordion editor с drag-and-drop chains, routing visual editor, YAML editor с подсветкой), 3 новых API endpoints, validate_config + save_config, auto-backup + rollback
- `session-41` — Soul + Memory System Review: team review (3 QA agents), 16 фиксов (4 critical: DB locking, extraction throttle, eviction race, SQL param; 8 important: async I/O, config wiring, input validation, prompt injection protection). Soul Engine: personality/sentiment/relationship/reflection. Memory: 3-layer MemGPT-style (core + facts + episodic)
- `session-42` — Provider Failover Fix + Models UI: 2 critical fixes (Groq cascade 4→1 call, daily limit provider switch), POST /api/models/test endpoint, Models page UI redesign (health bar, provider cards, test buttons)
- `session-43` — SQLite Connection Pooling: singleton _PooledConnection, unified dual path, router budget check, graceful shutdown
- `session-44` — edit_file Parameter Fix + Mode Race Condition: LLM parameter aliasing (**kwargs normalization), WebSocket handler lazy mode load from DB

### Мета
- `status.md` — Актуальный снапшот состояния проекта (обновлять!)
