# Session 1 — 2026-02-26 — Инициализация проекта

## Что сделано

### Создание проекта
- База: 0xVoice2Code (Gex) — Telegram-бот на Python+Groq+aiogram
- Архитектура: ReAct агент (Think → Tool → Observe → Answer)
- Безопасность: бот отвечает только `TELEGRAM_USER_ID` из .env

### Провайдеры LLM
FEAT: 4 провайдера с auto-failover
- Groq: llama-3.3-70b-versatile + deepseek-r1-distill-llama-70b + Whisper STT
- Gemini: gemini-2.0-flash
- Cerebras: llama3.1-70b (после фикса 404)
- OpenRouter: gemma-3-27b-it:free / deepseek-r1:free (fallback)
- Маршрутизация: groq → gemini → cerebras → openrouter
- Cooldown 60s при 429, автоматический failover

### Базовые инструменты
FEAT: Начальный набор тулов
- `web_search` — DuckDuckGo (DDGS, не AsyncDDGS)
- `execute_python` — Sandboxed Python execution
- `get_system_info` — CPU/RAM/disk/processes
- `open_application` / `close_application` — управление приложениями
- `take_screenshot` — скриншот экрана
- `type_text` / `press_key` — ввод текста и горячие клавиши
- `media_control` — play/pause/next/prev
- `open_url` — открытие URL
- `get_clipboard` / `set_clipboard` — буфер обмена

### Telegram UI
FEAT: Полный редизайн интерфейса
- Все тексты на русском
- `/start` — инлайн-кнопки (Статус, Голос, Очистить, Поиск, Помощь)
- `/status` — визуальный дашборд с прогресс-барами
- Под каждым ответом кнопки: Продолжить / Скопировать / Очистить
- Голос переключается кнопкой
- Индикатор "Думаю..." при обработке

### Аудио
FEAT: STT + TTS
- Groq Whisper (whisper-large-v3-turbo) для распознавания голоса
- edge-tts для синтеза речи (безлимитный)
- Голоса: ru-RU-SvetlanaNeural / en-US-AriaNeural

### Память
FEAT: SQLite + FTS5
- Таблицы: memories, conversations
- Полнотекстовый поиск по воспоминаниям
- WAL mode для concurrent writes

## Баги и фиксы

FIX: duckduckgo_search — AsyncDDGS удалён, заменён на DDGS
  Файл: `tools/web_search.py`

FIX: OpenRouter 402 Venice — API key spend limit exceeded
  Файл: `providers/openrouter_provider.py` — ignore Venice через provider prefs

FIX: OpenRouter 404 — "No endpoints found matching your data policy"
  Решение: включить "Enable free endpoints" в настройках приватности

FIX: Groq tool_use_failed (400) — Llama 3.3 генерирует Hermes-формат
  Файл: `providers/groq_provider.py` — ретрай без tools

FIX: Cerebras 404 — llama-3.3-70b не существует
  Файл: `providers/cerebras_provider.py` — сменить на llama3.1-70b

FIX: Gemini 404 + "Unknown field: default"
  Файлы: `providers/gemini_provider.py`, `tools/registry.py` — `_strip_defaults()`

## Новые файлы
Весь проект создан с нуля (структура в CLAUDE.md)

## Конфиг
```
TELEGRAM_BOT_TOKEN, TELEGRAM_USER_ID
GROQ_API_KEY, GEMINI_API_KEY, CEREBRAS_API_KEY, OPENROUTER_API_KEY
ELEVENLABS_API_KEY (optional)
VOICE_RESPONSES=false
```
