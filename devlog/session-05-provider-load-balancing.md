# Session 5 — 2026-02-26 — Provider Load Balancing & TPM Optimization

## Что сделано

### REFACTOR: Dual routing tables — специализация провайдеров по сложности задачи
**Файл:** `core/router.py`
- Добавлена `ROUTING_TABLE_LIGHT` — для простых задач Gemini/Cerebras идут первыми
- Heavy tasks: groq → gemini/openrouter → cerebras (как было)
- Light tasks: gemini → cerebras → groq → openrouter (новое)
- Reasoning: groq → openrouter (deepseek-r1) → gemini → cerebras
- `select_provider()` принимает `estimated_tokens` для TPM-проверки
- Дифференцированные cooldown: TPM=3с, RPM/RPD=60с, error=30с

### FEAT: TPM tracking + smart retry в Groq
**Файл:** `providers/groq_provider.py`
- `_tpm_log: deque` — трекинг (timestamp, token_count) за последнюю минуту
- `has_tpm_budget(estimated_tokens)` — проверка остатка TPM перед запросом
- `_parse_tpm_retry_seconds()` — парсинг "try again in 670ms" из 429 ошибок
- Smart retry: TPM 429 → sleep(retry_ms + 300ms) → повтор (вместо failover)
- RPM/RPD 429 → raise, пусть router делает failover

### FEAT: Compact tool schema mode
**Файл:** `tools/registry.py`
- `get_compact_schema(user_message)` — 3-5 тулов вместо 14 (~300 vs ~2000 tokens)
- `_COMPACT_FALLBACK` — минимальный набор: open/close app, execute_python, web_search
- Keyword-группы добавляются как и раньше, но без core bloat

### REFACTOR: Orchestrator — compact tools + mid-loop re-routing
**Файл:** `core/orchestrator.py`
- `_select_tools_schema()` — compact для simple tasks, full для complex
- `_maybe_reroute()` — между раундами agent loop проверяет TPM бюджет провайдера
- `_classify_and_set_cooldown()` — единое место классификации 429 ошибок
- `_estimate_tokens()` — грубая оценка токенов (chars/4 + tools*150)
- `_get_completion()` теперь передаёт `prefer_light` при fallback

### FIX: BaseProvider — TPM interface
**Файл:** `providers/base.py`
- `has_tpm_budget(estimated_tokens) -> bool` — default True, override в Groq

## Изменённые файлы
- `providers/base.py`
- `providers/groq_provider.py`
- `core/router.py`
- `core/orchestrator.py`
- `tools/registry.py`

## Проблема которую решали
Groq free tier: 6000 TPM. 14 core tool schemas = ~2000 tokens. 2 раунда ReAct = 429 TPM exceeded.
Все 3 других провайдера простаивали — router всегда выбирал Groq первым.
60с cooldown на любой 429 был overkill для TPM (Groq говорит "retry in 670ms").

## Что изменилось
- Простые задачи ("открой блокнот") → Gemini Flash (без TPM проблем)
- Groq сохранён для heavy reasoning/coding (где его скорость нужна)
- TPM ошибки: wait 670ms + retry, не 60с cooldown
- Compact tools: ~300 tokens вместо ~2000 для простых задач
- Mid-loop re-routing: если TPM кончается — переключение на другой провайдер

## Известные проблемы / TODO
- [ ] Cerebras llama3.1-8b может плохо работать с tool calling — мониторить
- [ ] TPM_LIMIT=6000 захардкожен — если Groq обновит лимиты, обновить
- [ ] OpenRouter free models могут быть медленными — мониторить latency
