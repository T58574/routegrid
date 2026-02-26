# Session 12 — 2026-02-26 — Phase 3: Symbiont

## Что сделано

### FEAT: SymbiontEngine — координатор проактивного поведения
- **Файл:** `symbiont/engine.py`
- Центральный координатор: управляет мониторами, привычками, алертами
- Загружает конфиги мониторов из DB, регистрирует scheduler jobs
- Дедупликация алертов (2ч окно через `monitor_alerts` таблицу)
- `on_user_message()` — хук для habit tracker на каждое сообщение
- `configure_monitor()` — live update конфигов мониторов

### FEAT: 3 фоновых монитора
- **Файл:** `symbiont/monitors.py`
- **SystemMonitor** (30 мин): CPU >80% sustained (2 проверки подряд), RAM >85%, Disk >90%, top CPU process >50%
- **CryptoMonitor** (15 мин): BTC/ETH через CoinGecko API, алерт при >5% изменении цены
- **NewsMonitor** (60 мин): мониторинг по ключевым словам через DuckDuckGo, дедупликация по URL hash
- Все мониторы graceful при ошибках (log warning, не крашат)

### FEAT: HabitTracker — обучение привычкам
- **Файл:** `symbiont/habits.py`
- Трекает 3 типа паттернов: time_activity, topic_frequency, tool_usage
- Keyword-based topic extraction (8 категорий: crypto, weather, code, system, web, files, news, notes)
- Confidence scoring: `min(1.0, frequency / 10)` — 10 повторений = подтверждённая привычка
- Decay: не видели 14 дней → confidence *= 0.8; frequency < 3 и 30+ дней → удаление
- In-memory кэш + SQLite persistence
- `get_habits_context()` — natural language для system prompt injection

### FEAT: BriefingGenerator — умный утренний дайджест
- **Файл:** `symbiont/briefing.py`
- Собирает: погода, напоминания, задачи, крипта, система, неотправленные алерты
- Отправляет в LLM (cheapest provider) для генерации natural language брифинга
- Fallback форматирование если LLM недоступен
- Заменяет raw `send_daily_digest()` в scheduler

### FEAT: 3 новых LLM-тула
- **Файл:** `tools/symbiont_tools.py`
- `manage_monitor(action, monitor_type, config)` — enable/disable/configure/status мониторов
- `get_my_habits()` — показать обнаруженные привычки
- `set_briefing_preference(key, value)` — настройка брифинга (город, включение секций, время)
- Keyword группа: монитор, привычк, брифинг, monitor, habit, briefing

### FEAT: DB schema — 3 новые таблицы
- **Файл:** `memory/db.py`
- `user_patterns` — паттерны привычек (type, key, data JSON, frequency, confidence)
- `monitor_configs` — конфигурация мониторов (type UNIQUE, config JSON, enabled)
- `monitor_alerts` — лог алертов для дедупликации (type, key, data JSON, delivered)

### FEAT: Config — 6 новых настроек
- **Файл:** `config.py`
- `default_city = "Ekaterinburg"`, `briefing_enabled = True`
- `monitor_system_interval = 30`, `monitor_crypto_interval = 15`, `monitor_news_interval = 60`
- `crypto_alert_threshold = 5.0`

### FIX: Lead review fixes (поверх имплементации)
- `datetime.utcnow()` → `datetime.now(timezone.utc)` (deprecated в Python 3.12)
- `cls.__new__` + `cls.__init__` pattern → нормальный `cls()` конструктор
- Blocking `psutil.cpu_percent(interval=0.5)` в briefing → `asyncio.to_thread()`
- Redundant `import json as _json` → использование уже импортированного `json`
- `settings.default_city` fallback для города в утреннем брифинге

## Новые файлы
- `symbiont/__init__.py`
- `symbiont/engine.py`
- `symbiont/monitors.py`
- `symbiont/habits.py`
- `symbiont/briefing.py`
- `tools/symbiont_tools.py`
- `.claude/plans/phase3-symbiont.md`

## Изменённые файлы
- `memory/db.py` — +3 таблицы
- `config.py` — +6 настроек, default_city = Ekaterinburg
- `scheduler/jobs.py` — smart briefing, habit analysis job, symbiont engine ref
- `tools/registry.py` — symbiont tools registration + keyword group
- `interfaces/telegram_bot.py` — /monitors, habit tracking hook, engine wiring
- `core/context.py` — _habits_context injection, refresh_symbiont_context()
- `main.py` — SymbiontEngine creation and wiring

## Конфиг
```
DEFAULT_CITY=Ekaterinburg    # опционально, дефолт в config.py
```

## Известные проблемы / TODO
- [ ] Протестировать end-to-end (запустить бота, проверить мониторы)
- [ ] CryptoMonitor: первый check не генерит алерты (нет предыдущих цен) — by design
- [ ] NewsMonitor: `_seen_urls` не персистится между рестартами
- [ ] HabitTracker: suggest_automation() пока только для morning_crypto, расширить
- [ ] Supabase: новые таблицы не в schema.sql (только SQLite)
