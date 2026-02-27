# Session 24 — 2026-02-26 — Router & Orchestrator Improvements

## Что сделано

### REFACTOR: Extract shared agent loop (core/orchestrator.py)
- `process_message()` и `process_message_stream()` были ~70% дублированы (609 строк)
- Создан `_agent_loop()` — shared async generator, yields typed events `(event_type, data)`
- Event types: "skill", "tool", "text", "chunk", "error"
- Оба public метода стали thin wrappers (~15 строк каждый)
- `process_message` собирает все events в строку
- `process_message_stream` yield'ит chunks + TOOL_MARKER для tool events
- Итого: 609 → 395 строк (-35%)

### FEAT: Parallel tool execution (core/orchestrator.py)
- Новый метод `_execute_tool_calls()` — парсит, валидирует, запускает tool calls параллельно через `asyncio.gather()`
- Каждый tool call обёрнут в `asyncio.wait_for(timeout=30)` для защиты от зависаний
- `asyncio.gather` сохраняет порядок результатов → tool_call_id mapping корректен
- В streaming mode: tool markers yield'ятся ДО параллельного выполнения (все сразу)

### FEAT: Provider health tracking (core/router.py)
- `report_success(name)` — health += 0.1, reset failures counter
- `report_failure(name)` — health -= 0.3, exponential backoff: `COOLDOWN_ERROR * 2^min(failures-1, 4)`
- `report_latency(name, seconds)` — sliding window из 10 последних замеров
- `get_avg_latency(name)` — средняя латентность провайдера
- Health check в `select_provider()`: skip providers с health < 0.3
- Latency tiebreaker: среди равных по приоритету провайдеров выбирается самый быстрый

### FEAT: Capability-based model filtering (core/router.py, providers/base.py)
- `_TASK_CAPABILITIES` dict: VISION → "vision", CODING → "coding"
- `required_capabilities` param в `get_model_for_task()` — проверяет `model_metadata.capabilities`
- Модель без "tools" capability не будет выбрана для tool-calling запроса
- Backwards compatible: пустой список = без фильтрации

### FEAT: Session token/cost tracking (core/orchestrator.py)
- `_total_input_tokens`, `_total_output_tokens`, `_total_requests`, `_providers_used`
- `get_session_stats()` → dict со всеми метриками
- Логируется после каждого завершённого запроса
- Аккумулируется в `_get_completion()` после каждого успешного вызова

### REFACTOR: Remove dead code (core/router.py)
- Удалён `ProviderRouter.complete()` (~60 строк) — не использовался оркестратором
- Оркестратор всегда использовал `select_provider()` + прямой `provider.complete()`

### FEAT: Health/latency feedback loop (core/orchestrator.py → core/router.py)
- `_get_completion()`: `report_success()` + `report_latency()` на успех
- `_classify_and_set_cooldown()`: `report_failure()` на non-rate-limit ошибках
- `time.monotonic()` для замеров (не `time.time()`)

## Изменённые файлы
- `core/orchestrator.py` — major refactoring (609 → 395 строк)
- `core/router.py` — health/latency tracking + capability filtering (203 → 215 строк)
- `providers/base.py` — `required_capabilities` param в `get_model_for_task()`

## Архитектура после изменений

```
Router
├── select_provider() — health scoring + latency tiebreaker + capability filter
├── report_success() / report_failure() — feedback loop
├── report_latency() — sliding window (10 samples)
├── Exponential backoff: 30s * 2^min(failures-1, 4)
└── Health threshold: skip < 0.3

Orchestrator
├── _agent_loop() — core async generator, yields typed events
├── _execute_tool_calls() — parallel execution via asyncio.gather()
├── process_message() — thin wrapper, returns str
├── process_message_stream() — thin wrapper, yields str
├── get_session_stats() — token/cost aggregation
└── _get_completion() — health/latency reporting
```

## Известные проблемы / TODO
- Дупликация кода всё ещё в process_message/process_message_stream до _agent_loop (translation + skill check ~10 строк) — сейчас полностью в _agent_loop
- Token estimation по-прежнему грубая (4 chars/token) — можно улучшить с tiktoken
- Нет persisted health state (сбрасывается при перезапуске) — ок для single-user бота
