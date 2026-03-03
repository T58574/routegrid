# NEXUS — Текущий статус

**Обновлено:** 2026-03-03 (session 65)

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents (13 персон, 3 tier-а), 9 LLM провайдеров (~43 модели), 37+ тулов, Web UI (10+ разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only. NEXUS знает свой код и может его редактировать (edit_file + list_project + NEXUS.md injection). MCP Factory: создание кастомных MCP серверов через Web UI визард + hot-deploy + AI code generation + validation pipeline. Claude Code ecosystem: 5 hooks, 3 агента, /verify skill, 5 MCP серверов. Gamification: RPG-стиль прогресс трекинг с XP, уровнями, достижениями, стриками + session achievements showcase. Models Config UI: полноценное управление models.yaml через Web UI (4 таба). Provider failover: 3-уровневая классификация ошибок, auto-disable провайдера на 1h при daily limit. Soul Engine: personality/sentiment/relationship tracking + nightly self-reflection. Memory System: 3-layer (core memory + semantic facts + episodic) с LLM extraction + maintenance decay. Multi-Agent: complexity gate, tier-aware model selection, error tracking + LLM analysis, clarifying questions, configurable auto-decomposition.

## Статистика
- Python-файлов: ~151 | Тулов: 37 native (+ MCP external) | LLM моделей: ~43 (9 провайдеров)
- SQLite таблиц: 38 | REST endpoints: 157+ | ENV: 21 | Фидов: 9 (6 источников)
- JS модулей: 23 | CSS компонентов: 10+

## Последние изменения (session 65)
- FEAT: Новый tool `fetch_webpage_jina` — чтение страниц через `https://r.jina.ai/` (plain text, 4k char cap)
- FEAT: Интеграция в core tools + алиасы (`jina`, `jina_reader`)
- FEAT: Добавлен в whitelist персон `researcher`/`analyst` и отображение в Web UI

## Предыдущие (session 64)
- FEAT: Complexity gate — простые задачи (score<=3) идут одним агентом без LLM-декомпозиции
- FEAT: Model tier awareness — AgentSpec.tier, tier-based provider selection, persona tiers в agents.yaml
- FEAT: Error tracking — orchestrator_errors таблица + LLM analysis + API endpoints
- FEAT: Clarifying questions — preflight LLM check + frontend integration в _smartDecompose
- FEAT: Auto-decomposition settings — 6 настроек в config + runtime API + Web UI panel
- FEAT: Jarvis-style agent prompts — 13 персон, tier distribution T1/T2/T3
- FIX: Round explosion — complexity-based round capping + settings max_rounds
- REFACTOR: Удалены dead non-stream methods (~145 LOC)

## Предыдущие (session 63)
- FIX (CI): config.py — telegram_bot_token, telegram_user_id, groq_api_key теперь опциональные с дефолтами.
- CLEANUP: удалены мусорные ветки test/collab-flow-* и test/collab-e2e-*.

## Предыдущие (session 62)
- Orchestrator UI full redesign: 3-column layout (Control+Timeline | SVG Graph | Result)
- SVG Bezier curve connections between agent nodes with animated edges
- Agent graph nodes enlarged: status icon, backend icon, name, role, model, tokens, time
- Result panel: full right column, sticky header, status border
- Performance: rAF-based render scheduling, debounced resize handler

## Предыдущие (session 61)
- Session Achievements Showcase: автоматические достижения на основе session_messages
- MVP spec: docs/session-achievements-mvp.md
- DB migration v3: session_achievement_unlocks, session_achievement_summary
- API endpoints: 4 новых для achievements
- Sessions UI showcase в web/js/sessions.js

## Предыдущие (session 60)
- Improved Multi-Orchestrator UI readability for Codex/CLI steps
- Token display clarified for CLI backends (in: н/д · out: ~N)

## Активные TODO

### Высокий
- [ ] End-to-end тест (запуск, фиды, брифинг, mood check)
- [ ] Web UI для Core Memory / Soul (backend API ready)

### Средний
- [ ] MCP Factory: авто-установка pip зависимостей для сгенерированных серверов
- [ ] MCP Factory: полная валидация (start server + list_tools + shutdown)
- [ ] Gamification: интеграция прогресса в утренний брифинг

### Низкий / идеи
- [ ] Плагинная система для тулов
- [ ] Мультиязычный системный промпт
- [ ] LLM-powered content ranking по привычкам

