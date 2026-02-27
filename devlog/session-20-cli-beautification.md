# Session 20 — 2026-02-26 — CLI Beautification

## Что сделано

FEAT: `cli/` пакет — Rich-based красивый консольный вывод для NEXUS
- `cli/console.py` — Rich Console с кастомной NEXUS темой (cyan/magenta/green) + UTF-8 фикс для Windows (cp1251 → utf-8 через reconfigure)
- `cli/banner.py` — ASCII-арт баннер NEXUS в Rich Panel, версия Python, дата
- `cli/logging_config.py` — RichHandler заменил logging.basicConfig, цветные логи, красивые трейсбеки, 10 noisy loggers заглушены
- `cli/startup.py` — StartupDisplay: пошаговый статус компонентов (✓/⚠/✗/○) + summary таблица (providers, tools, feeds, monitors, storage, web url)
- `cli/setup.py` — Интерактивный CLI setup: `python main.py setup anthropic` для OAuth токена (claude setup-token + ручной ввод + тест + сохранение в .env)

REFACTOR: `main.py` — интеграция cli/
- Заменил `logging.basicConfig()` на `setup_logging()` из cli
- Добавил `print_banner()` при старте
- Обернул инициализацию компонентов в `startup.step()` (13 шагов)
- Добавил `startup.summary()` с агрегированной статистикой перед запуском web server
- `startup.shutdown()` в finally блоке
- CLI arg parsing: `run_cli(sys.argv[1:])` перед `asyncio.run(main())`

FIX: `log_time_format` передаётся в RichHandler напрямую (datefmt на Formatter игнорировался RichHandler)
FIX: `monitors: 3` hardcode → `len(symbiont_engine.monitors)`
FIX: `content_manager._feeds` → `content_manager.get_feeds()` (по конвенции из CLAUDE.md)

## Новые файлы
- `cli/__init__.py` — экспорт пакета
- `cli/console.py` — Rich Console + тема + Windows UTF-8
- `cli/banner.py` — ASCII-арт баннер
- `cli/logging_config.py` — Rich logging handler
- `cli/startup.py` — StartupDisplay класс
- `cli/setup.py` — Интерактивный CLI setup (Anthropic OAuth)

## Изменённые файлы
- `main.py` — полная интеграция cli/, CLI arg parsing
- `requirements.txt` — добавлен `rich>=13.0.0`

## Конфиг
Новых env-переменных нет.

## Зависимости
- `rich>=13.0.0` (установлен 14.3.3, потянул pygments + markdown-it-py)

## Известные проблемы / TODO
- `cli/setup.py` пока только `setup anthropic` — расширить на другие провайдеры (Groq, Gemini, etc.)
- QA заметил: тема-ключ `"dim"` перекрывает встроенный Rich стиль — рассмотреть переименование в `"muted"`
- `startup.py` содержит `summary()` + `show_summary()` — можно сократить до одного метода
