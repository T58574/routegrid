# Session 10 — 2026-02-26 — Phase 2: Architecture Improvements

## Что сделано

### FEAT: Model capability metadata (2.1)
- `data/models.yaml`: секция `model_tiers` заменена на `model_metadata` — 17 моделей с `tier`, `context_window`, `capabilities`
- `providers/loader.py`: `ModelConfig.model_tiers` → `model_metadata`, derive `model_tiers` dict для backward compat
- `providers/base.py`: добавлен `get_model_context_window(model) -> int` (default 8192)

### FEAT: Manual mode switch (2.2)
- `interfaces/telegram_bot.py`: добавлены кнопки Light/Heavy/Auto, `_user_mode` dict, 3 callback handlers с auth checks
- `core/orchestrator.py`: `force_light: bool | None = None` параметр в `process_message()` и `process_message_stream()`

### FEAT: Context compression pipeline (2.3)
- `core/context.py`: `MAX_TOOL_RESULT_LENGTH = 2000` — truncation в `add_tool_result()`
- `get_context_token_estimate()` — rough token count (chars // 4)
- `maybe_summarize()` теперь триггерится на message count ИЛИ token estimate > 12K

### FEAT: Task continuity token (2.4)
- `core/context.py`: `task_brief` field, injection в system prompt через `<current_task>` тег
- `core/orchestrator.py`: `_build_task_brief()` helper, set on model rotation, cleared after response
- `tool_calls_log` tracking в обоих process methods

### FIX: Phase 1 QA findings
- `core/skills.py`: заякорены оставшиеся паттерны — currency (`^...$`), news (`^...$`)
- `core/orchestrator.py`: добавлен `maybe_summarize()` в max-rounds fallback paths
- `interfaces/telegram_bot.py`: добавлены `_is_authorized()` checks в mode callback handlers

## Изменённые файлы
- `data/models.yaml` — model_metadata вместо model_tiers
- `providers/loader.py` — ModelConfig.model_metadata, derive model_tiers
- `providers/base.py` — get_model_context_window()
- `core/orchestrator.py` — force_light param, task_brief logic, tool_calls_log
- `core/context.py` — truncation, token estimate, task_brief field
- `core/skills.py` — anchored remaining patterns
- `interfaces/telegram_bot.py` — mode buttons, callbacks, auth checks

## Известные проблемы / TODO
- [ ] Phase 3: Smart intent detection (replace skills for complex phrases)
- [ ] Phase 3: Stream with tools support
- [ ] Phase 3: Proactive behavior (digest, auto-suggest)
- [ ] model_metadata capabilities not yet consumed (future: tool filtering by capability)
