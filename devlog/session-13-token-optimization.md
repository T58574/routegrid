# Session 13 — 2026-02-26 — Token Optimization

## Что сделано

REFACTOR: Полный переход LLM-facing кода с русского на английский для экономии токенов.
Кириллица токенизируется в 2-3 раза хуже английского, что критично при лимитах TPM (Groq 15K) и RPD.

### Системный промпт → English
- `core/context.py`: SYSTEM_PROMPT переписан на английский, сжат
- Добавлена инструкция "User speaks Russian. Respond in Russian." — LLM отвечает на русском, но промпт экономит ~80-110 токенов/запрос

### Оркестратор → English
- `core/orchestrator.py`: auto-continue сообщения, ошибки, fallback-и → английский
- Интеграция Translator: `context_content` = переведённый текст для LLM контекста, `content` = оригинал для skill matching, memory, keyword detection

### Tool results → English (15 файлов)
- `tools/pc_control.py`, `file_management.py`, `shell.py`, `git_tools.py`, `window_management.py`, `volume_control.py`
- `tools/notes.py`, `reminders.py`, `weather.py`, `currency.py`, `news.py`, `web_reader.py`
- `tools/symbiont_tools.py`, `code_exec.py`, `system_info.py` (проверены)
- Все return-строки переведены. Схемы тулов (descriptions) и так были на английском.
- Русский остался только в schema examples (e.g. 'Москва', 'блокнот') — допустимо, это примеры валидного ввода.

### Translator module (NEW)
- `utils/translator.py`: Translator class
  - `is_russian()` — детект кириллицы (>50% alpha символов)
  - `to_english()` — async перевод через `deep-translator` (Google Translate, бесплатно)
  - Lazy import, graceful fallback при ошибках
- `deep-translator>=1.11.0` добавлен в requirements.txt

### Pipeline integration
- `main.py`: создаёт Translator, передаёт в Orchestrator
- Orchestrator: переводит user input перед добавлением в контекст
- Original content используется для: skill matching, memory queries, task type detection, tool keyword matching
- Translated content используется для: LLM context (system prompt + messages)

## Новые файлы
- `utils/translator.py`
- `devlog/session-13-token-optimization.md`
- `.claude/plans/token-optimization.md`

## Изменённые файлы
- `core/context.py` — system prompt
- `core/orchestrator.py` — messages + translator integration
- `main.py` — translator wiring
- `requirements.txt` — deep-translator
- `tools/pc_control.py`, `tools/file_management.py`, `tools/shell.py`, `tools/git_tools.py`
- `tools/window_management.py`, `tools/volume_control.py`
- `tools/notes.py`, `tools/reminders.py`, `tools/weather.py`, `tools/currency.py`
- `tools/news.py`, `tools/web_reader.py`, `tools/symbiont_tools.py`

## Конфиг
- Новая зависимость: `deep-translator>=1.11.0` (pip install)

## Оценка экономии
- Системный промпт: ~80-110 токенов/запрос
- Tool results (в среднем 2 tool calls): ~40-100 токенов
- User input translation: ~30-100 токенов
- **Итого: ~150-300 токенов/запрос (30-50% reduction)**

## Что НЕ менялось (и не должно)
- `_TOOL_STATUS` в telegram_bot.py — UI labels, не идут в LLM
- `_AUTO_CONTINUE_PHRASES`, `_PLAN_MARKERS` — matching patterns, не идут в LLM
- `_GROUP_KEYWORDS` в registry.py — matching patterns с русскими + английскими ключевыми словами
- `_detect_task_type`, `_is_simple_task` — используют оригинальный контент
- Кнопки и интерфейс Telegram — остались на русском

## Известные проблемы / TODO
- Google Translate rate limits на бесплатном тире (обычно щедрые, но при интенсивном использовании могут быть)
- Translation может терять нюансы в сложных запросах
- При падении translation API — fallback на оригинал (безопасно)
