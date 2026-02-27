# Session 26 — 2026-02-27 — Multi-step Planning Agent

## Что сделано

FEAT: **Система многошагового планирования** — NEXUS теперь автоматически декомпозирует сложные задачи на шаги и выполняет их последовательно через ReAct loop.

### core/planner.py (НОВЫЙ)
- `PlanStep` / `AgentPlan` — dataclass-ы для плана и шагов (pending → in_progress → completed/failed)
- `AgentPlanner.should_plan()` — эвристическое определение сложности задачи (мульти-шаг кейворды, 2+ глагола действия, сложные паттерны). Нулевая стоимость в токенах.
- `AgentPlanner.create_plan()` — LLM генерирует план из 2-5 шагов (JSON), lightweight call
- `AgentPlan.get_context_string()` — компактное представление плана для инъекции в system prompt
- `AgentPlan.to_dict()` — сериализация для WebSocket

### core/orchestrator.py (ИЗМЕНЁН)
- Planning check после выбора провайдера: `should_plan()` → `create_plan()` → yield "plan" event
- Динамический `max_rounds = MAX_TOOL_ROUNDS × кол-во шагов` (чтобы план из 5 шагов не упёрся в 10 раундов)
- Plan step advancement: после финального ответа LLM (без tool calls) — проверка плана, переход к следующему шагу
- Новые event types: "plan", "plan_step", "plan_complete"
- `process_message_stream()` форвардит plan events через Unicode PUA маркеры (как TOOL_MARKER)
- Cleanup `_plan_context` во всех exit paths: cancel, error, max rounds, normal completion

### core/context.py (ИЗМЕНЁН)
- `_plan_context: str` — инъекция в system prompt как `<execution_plan>` секция
- Очистка в `clear()`

### interfaces/web_server.py (ИЗМЕНЁН)
- `_PLAN_EVENT_RE` regex для парсинга plan маркеров
- Обработка plan events в ws_chat: parse → send JSON через WebSocket

### web/js/api.js (ИЗМЕНЁН)
- `_onPlan`, `_onPlanStep`, `_onPlanComplete` callbacks
- `connectChat()` принимает 3 новых параметра
- WebSocket message handler для plan/plan_step/plan_complete

### web/js/app.js (ИЗМЕНЁН)
- `connectChat()` вызов обновлён с plan callbacks

### web/js/chat.js (ИЗМЕНЁН)
- `_escapeHTML()` — XSS-safe экранирование для plan descriptions
- `_renderPlanHTML(plan)` — HTML-рендеринг панели плана с иконками статуса
- `onPlan(dataStr)` — создание plan panel в чате
- `onPlanStep(dataStr)` — обновление текущего шага
- `onPlanComplete(dataStr)` — финализация плана
- `_planEl` state variable, cleanup в `clearChat()`

### web/css/style.css (ИЗМЕНЁН)
- `.plan-panel` — панель плана (тёмная тема, 12px border-radius)
- `.plan-step-{pending|in_progress|completed|failed}` — стили для каждого статуса
- `.plan-step-in_progress .plan-step-icon` — пульсирующая анимация
- Цвета согласованы с проектной палитрой (teal accent #00e5c8, red #ff4466)

## Новые файлы
- `core/planner.py`

## Изменённые файлы
- `core/orchestrator.py`
- `core/context.py`
- `interfaces/web_server.py`
- `web/js/api.js`
- `web/js/app.js`
- `web/js/chat.js`
- `web/css/style.css`

## Архитектурные решения
- Planner как отдельный модуль (`core/planner.py`), не внутри Orchestrator — чистое разделение ответственности
- Эвристики `should_plan()` вместо LLM-классификации — нулевая стоимость на простых задачах
- Plan events через Unicode PUA маркеры (как TOOL_MARKER) — единый механизм, не ломает существующий стриминг
- Plan step advancement внутри существующего ReAct loop (не отдельный цикл) — минимальная инвазия в orchestrator
- XSS-safe рендеринг через `_escapeHTML()` (план данные от LLM могут содержать HTML)

## Известные проблемы / TODO
- [ ] Plan step advancement стоит перед auto-continue check — если LLM даёт acknowledgment вместо действия, шаг может завершиться преждевременно (minor edge case, MAX_AUTO_CONTINUES=2 лимитирует)
- [ ] Plan generation использует текущий провайдер/модель — можно оптимизировать, используя light-модель
- [ ] Нет UI для отмены/пропуска конкретного шага плана
- [ ] Нет persistence планов в SQLite (план живёт только в памяти текущей сессии)
