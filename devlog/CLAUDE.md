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
- `session-01-init.md` — Инициализация, провайдеры, базовые тулы, UI
- `session-02-streaming-context.md` — TTS, стриминг, система контекстов
- `session-03-tools-expansion.md` — Массовое расширение инструментов
- `session-04-smart-tools-scheduler.md` — Умная фильтрация, планировщик, заметки
- `session-05-provider-load-balancing.md` — Load balancing провайдеров, TPM tracking, compact tools
- `session-06-rate-limits-tool-fixes.md` — Фикс rate limits, web_search, Cerebras tool blocking, Unicode валидация
- `session-07-dynamic-model-management.md` — Config-driven модели, GenericOpenAIProvider, quirks, loader
- `session-08-auto-continue.md` — Auto-continue для ReAct loop, устранение "Продолжить" кнопки
- `session-09-critical-fixes.md` — Phase 1 critical fixes: tier routing, summarizer, tool safety, skills anchoring, provider exhaustion, quirks
- `session-10-phase2-architecture.md` — Phase 2: model metadata, mode switch, context compression, task continuity
- `session-11-critical-bugfixes.md` — Critical bugfixes: summarization, lock timeout, Gemini cap, hybrid masking, skills gate
- `session-12-phase3-symbiont.md` — Phase 3: SymbiontEngine, 3 монитора, HabitTracker, BriefingGenerator, 3 тула
- `session-13-token-optimization.md` — Token optimization: English prompts, tool results, translator module
- `session-14-phase4-content-platform.md` — Phase 4: ContentFeed platform, 9 фидов, enhanced briefing, mood tracking
- `session-15-interactive-guide.md` — Интерактивный /guide, обновлённый HELP_TEXT, единая _main_keyboard
- `session-16-web-interface.md` — Web UI: FastAPI + Vanilla JS, WebSocket чат, дашборд
- `session-17-web-security-review.md` — Web UI security review & fixes: XSS, CSP, token handling, validation, LAN IP detection
- `session-18-weather-open-meteo.md` — Weather: wttr.in → Open-Meteo (бесплатный, без ключей, расширенные данные)
- `session-19-telegram-to-webui-migration.md` — Миграция Telegram → Web UI: NotificationService, 13 endpoints, 6 фронтенд-страниц, telegram_bot stripped to alert-only
- `status.md` — Актуальный снапшот состояния проекта (обновлять!)
