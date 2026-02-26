# Session 4 — 2026-02-26 — Умная фильтрация тулов, планировщик, заметки

## Что сделано

### Smart Tool Filtering
FEAT: Keyword-activated tool groups
  Файл: `tools/registry.py`
  Проблема: 45+ тулов — слишком много для одного запроса, провайдеры тупят
  Решение: 8 core тулов всегда, остальные активируются по ключевым словам в сообщении
  Группы:
  - files (файл, папк, создай, удали, file, folder, delete, copy)
  - windows (окно, сверни, разверни, window, minimize, maximize)
  - volume (громкость, звук, тише, громче, mute, volume)
  - pc_control (скриншот, клавиш, напечатай, буфер, screenshot, type, key)
  - shell (команд, terminal, cmd, powershell, shell)
  - git (git, коммит, commit, push, pull, branch, diff)

### Заметки и напоминания
FEAT: Notes system
  Новый файл: `tools/notes.py`
  Инструменты: `create_note`, `list_notes`, `toggle_note`, `delete_note`
  Хранение в SQLite (таблица notes)

FEAT: Reminders system
  Новый файл: `tools/reminders.py`
  Инструменты: `create_reminder`, `list_reminders`, `delete_reminder`
  Одноразовые: ISO datetime
  Повторяющиеся: cron expression (minute hour day month day_of_week)
  Действия: "notify" (отправить сообщение) или "execute" (выполнить через LLM)
  Хранение в SQLite (таблица reminders)

FEAT: Session context injection
  Файл: `core/context.py`
  Активные TODO и сегодняшние напоминания автоматически инжектятся в системный промпт
  LLM видит: "У пользователя есть 3 заметки и 1 напоминание на сегодня"

### Планировщик
FEAT: APScheduler jobs
  Файл: `scheduler/jobs.py`
  `health_check` — каждые 30 мин, алерт если CPU>90%, RAM>90%, Disk>95%
  `daily_digest` — 09:00 МСК, сводка системы
  Загрузка пользовательских напоминаний при старте

### Telegram UI дополнения
FEAT: /apps — App launcher
  Категории приложений → список установленных → запуск через orchestrator

FEAT: Кнопки ответа обновлены
  Continue → Retry → Speak (вместо Copy/Clear)

FEAT: Cancel streaming
  Кнопка `/cancel` останавливает стриминг mid-response

FEAT: Tool status labels при стриминге
  "🔍 Ищу в интернете...", "🐍 Выполняю код...", "📁 Работаю с файлами..." и т.д.

### Провайдеры
FEAT: Groq vision model
  `meta-llama/llama-4-scout-17b-16e-instruct` для VISION задач

FEAT: Light models для простых задач
  Groq: `llama-3.1-8b-instant`
  Gemini: `gemini-2.0-flash-lite`
  OpenRouter: `google/gemma-3-12b-it:free`
  Автодетект простых задач → лёгкая модель

FEAT: Quota-aware routing
  >70% использования квоты → предпочитать light models
  >90% использования → депривилегировать провайдера

### БД
FEAT: Новые таблицы в SQLite
  Файл: `memory/db.py`
  Таблицы: `notes`, `reminders` (добавлены к существующим memories, conversations)

## Новые файлы
```
tools/notes.py
tools/reminders.py
```

## Изменённые файлы
```
tools/registry.py — smart filtering, группы тулов
core/context.py — session context injection (notes/reminders)
core/router.py — quota-aware routing, light model preference
memory/db.py — таблицы notes, reminders
scheduler/jobs.py — reminder loading, improved health check
interfaces/telegram_bot.py — /apps, cancel, retry, tool labels
providers/groq_provider.py — vision model, light model
providers/gemini_provider.py — light model
providers/openrouter_provider.py — light model
main.py — wiring notes/reminders/app database
config.py — DEFAULT_CITY
```

## Конфиг (добавлено)
```
DEFAULT_CITY= — город для утренней сводки погоды
```
