# Session 9 — 2026-02-26 — Critical Fixes (Phase 1)

## Что сделано

### FIX: Tier-aware model routing (Fix 1)
- Добавлена секция `model_tiers` в `data/models.yaml` — 17 моделей с тирами 1-3
- Удалены tier-3 модели (8b) из heavy coding/reasoning цепочек Groq и Cerebras
- `providers/base.py`: `get_model_for_task()` получил параметр `max_tier` — пропускает модели выше заданного тира
- `providers/loader.py`: парсит `model_tiers` из YAML, инжектит в каждый провайдер
- `core/router.py`: `select_provider()` передаёт `max_tier` в `get_model_for_task()`
- `core/orchestrator.py`: при re-route mid-loop передаёт `original_tier` — не даёт деградировать на слабую модель

### FIX: Activate summarizer (Fix 2)
- `core/orchestrator.py`: добавлен `await self.context.maybe_summarize()` после финального ответа в обоих `process_message()` и `process_message_stream()`
- Раньше summarizer вызывался только из `add_message_async()`, который orchestrator не использовал

### FIX: Tool execution safety (Fix 3)
- `core/orchestrator.py`: обёрнуты оба `self.tools.execute()` в try/except в process_message (L324) и process_message_stream (L478)
- Ошибка тула уходит в контекст LLM как строка — агент может объяснить ошибку или попробовать иначе

### FIX: Skills pattern anchoring (Fix 4)
- `core/skills.py`: добавлен length gate в `try_match()` — >8 слов или >80 символов → пропуск skill matching
- Заякорены (`^`) паттерны: open_app, close_app, news, web_search, create_note, currency
- "напиши скрипт и запусти у меня" больше не триггерит open_app("у меня")

### FIX: Provider exhaustion grace (Fix 5)
- `core/router.py`: добавлен третий проход (last resort) — игнорирует cooldown'ы если все провайдеры на кулдауне
- `core/orchestrator.py`: при result is None возвращает partial results из уже выполненных тулов вместо "Error: all providers failed"

### FIX: Quirks task type (Fix 6)
- `providers/quirks.py`: `ToolUseFailedRetry` теперь использует `_last_task_type` вместо хардкоженного `TaskType.CHAT`
- Coding task при retry остаётся на coding chain, а не переключается на chat модель

## Изменённые файлы
- `data/models.yaml` — model_tiers секция, очистка heavy chains
- `providers/base.py` — max_tier в get_model_for_task()
- `providers/loader.py` — парсинг model_tiers, ModelConfig dataclass
- `providers/quirks.py` — task_type вместо TaskType.CHAT
- `core/router.py` — max_tier param, last-resort pass
- `core/orchestrator.py` — tier routing, try/except tools, summarizer, partial results
- `core/skills.py` — pattern anchoring, length gate

## Известные проблемы / TODO
- [ ] Phase 2: Structured output for tool calls (если модели поддерживают)
- [ ] Phase 2: Tool schema caching / deduplication
- [ ] Интеграционное тестирование всех 7 фиксов
