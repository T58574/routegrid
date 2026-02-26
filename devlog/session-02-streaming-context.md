# Session 2 — 2026-02-26 — TTS, стриминг, система контекстов

Команда из 3 агентов работала параллельно. Все 12 runtime-проверок пройдены.

## Что сделано

### TTS улучшения
FEAT: Скорость чтения +20%
  Файлы: `audio/tts.py`, `config.py`
  `edge_tts.Communicate(text, voice, rate="+20%")`, настраивается через TTS_RATE

FEAT: Препроцессинг текста перед озвучкой
  `strip_for_tts()` в `utils/formatting.py` — очистка от markdown, URL, emoji, кодовых блоков

FEAT: Фоновый TTS
  `asyncio.create_task()` вместо `await _send_voice()`
  Текст приходит мгновенно, голос догоняет

FEAT: Автодетект языка
  30% кириллицы → русский голос, иначе английский

### Форматирование
FEAT: Markdown → Telegram HTML конвертер
  Новый файл: `utils/formatting.py`
  `md_to_telegram_html()` — bold, italic, code, links, headers, strikethrough, lists
  Fallback на plain text при TelegramBadRequest

FEAT: Дедупликация отправки ответов
  Единый `_send_formatted_response()` вместо копипасты в 4 местах

### Streaming ответов
FEAT: Real-time отображение
  Groq + Gemini поддерживают true async streaming
  Cerebras + OpenRouter — fallback на обычный complete()
  Редактирование сообщения каждые ~800мс с накопленным текстом
  `process_message_stream()` в orchestrator — async generator

### Система контекстов (облачная)
Архитектура вдохновлена Claude Code. Три слоя:
1. System Identity (статичный промпт)
2. Persistent Memory (облако / SQLite)
3. Conversation Context (суммаризация при переполнении)

FEAT: Storage adapter pattern
  Новые файлы: `memory/storage/base.py`, `sqlite_backend.py`, `supabase_backend.py`
  StorageBackend ABC — методы для memories, conversations, summaries, preferences
  SQLiteBackend — рефакторинг существующей логики
  SupabaseBackend — PostgreSQL через supabase-py, FTS через tsvector
  `get_backend()` factory — автовыбор по конфигу

FEAT: Supabase SQL схема
  Новый файл: `memory/storage/schema.sql`
  Таблицы: memories, conversations, summaries, user_preferences
  GIN индекс для полнотекстового поиска (русский), RLS policies

FEAT: Context summarizer
  Новый файл: `memory/summarizer.py`
  LLM-суммаризация при >30 сообщений, fallback на обрезку

FEAT: Smart context assembly
  Файл: `core/context.py`
  Сборка: system prompt → summaries → memories → conversation
  `add_message_async()` — персистенция, `maybe_summarize()` — авто-суммаризация

## Новые файлы
```
utils/__init__.py
utils/formatting.py
memory/storage/__init__.py
memory/storage/base.py
memory/storage/sqlite_backend.py
memory/storage/supabase_backend.py
memory/storage/schema.sql
memory/summarizer.py
```

## Конфиг (добавлено)
```
TTS_RATE=+20%
TTS_VOICE_RU=ru-RU-SvetlanaNeural
TTS_VOICE_EN=en-US-AriaNeural
SUPABASE_URL=
SUPABASE_KEY=
STORAGE_BACKEND=auto
CONTEXT_MAX_MESSAGES=30
SUMMARY_BATCH_SIZE=20
```
