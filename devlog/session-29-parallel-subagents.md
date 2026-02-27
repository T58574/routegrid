# Session 29 — 2026-02-27 — Sub-Agent Parallel Execution

## Что сделано

### FEAT: Параллельное выполнение подзадач через sub-agents
Когда пользователь просит выполнить несколько независимых задач (например "проверь погоду, курс биткоина и новости"), NEXUS теперь:
1. Определяет возможность параллелизации (AgentPlanner.should_parallelize)
2. Генерирует параллельный план через LLM (groups of steps)
3. Запускает лёгких sub-agents через asyncio.gather (каждый — мини agent loop)
4. Собирает результаты и синтезирует единый ответ
5. Показывает прогресс в Web UI (параллельные "дорожки" с анимацией)

### Архитектура
- **SubAgent** — минимальный agent loop: system prompt + task + tools + 5 max rounds. Без translation, memory, planning, self-correction.
- **SubAgentCoordinator** — группы выполняются последовательно, шаги внутри группы — параллельно. asyncio.Semaphore(3) на LLM вызовы.
- **ResultAggregator** — формирует synthesis prompt для финального LLM вызова.
- **Fallback** — при любой ошибке падает в обычный sequential flow.

### Routing
- `should_plan()` (sequential keywords) проверяется первым
- `should_parallelize()` (conjunction + verbs) — только если sequential plan не создан
- LLM-generated plan имеет `has_parallelism` check — если один шаг, fallback

## Новые файлы
- `core/subagent.py` — SubAgent, SubAgentCoordinator, ResultAggregator, SubAgentResult (~290 lines)

## Изменённые файлы
- `core/planner.py` — ParallelPlanStep, ExecutionGroup, ParallelPlan dataclasses; should_parallelize(), create_parallel_plan() методы; _PARALLEL_PLAN_PROMPT
- `core/orchestrator.py` — import SubAgentCoordinator/ResultAggregator; parallel branch в _agent_loop(); _run_parallel() метод; новые event types в process_message_stream()
- `interfaces/web_server.py` — _SUBAGENT_EVENT_RE regex; dispatch parallel_plan/subagent_event/parallel_plan_complete
- `web/js/chat.js` — onParallelPlan(), onSubagentEvent(), onParallelPlanComplete(); _renderParallelPlanHTML()
- `web/js/api.js` — connectChat() расширен до 10 параметров; 3 новых event dispatch
- `web/js/app.js` — wiring 3 новых callbacks
- `web/css/style.css` — .parallel-lanes, .parallel-lane-*, .parallel-group-label стили
- `config.py` — 4 новых поля: subagent_max_concurrent, subagent_max_rounds, subagent_timeout, subagent_enabled

## Конфиг
Новые env-переменные (с defaults, не обязательны):
- `SUBAGENT_MAX_CONCURRENT=3` — макс. параллельных LLM вызовов
- `SUBAGENT_MAX_ROUNDS=5` — макс. раундов agent loop
- `SUBAGENT_TIMEOUT=120` — таймаут sub-agent в секундах
- `SUBAGENT_ENABLED=true` — вкл/выкл параллельного выполнения

## Event Flow
```
Orchestrator._agent_loop()
  → should_parallelize() → create_parallel_plan()
  → _run_parallel() yields events:
    → "parallel_plan" (JSON plan)
    → "subagent_event" (start/tool/complete/error per step)
    → "parallel_plan_complete" (final plan state)
    → "text"/"chunk" (synthesized response)

process_message_stream() encodes as PUA-delimited markers
  → web_server.py regex extracts → JSON via WebSocket
    → api.js dispatches to chat.js handlers
      → DOM updates (lane status, icons, tool names)
```

## Известные проблемы / TODO
- [ ] End-to-end тест с реальными провайдерами
- [ ] Synthesis prompt добавляется как "user" message — может загромождать контекст
