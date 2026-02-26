# Session 19 — 2026-02-26 — Миграция с Telegram на Web UI

## Что сделано

### FEAT: NotificationService — единая абстракция уведомлений
- `interfaces/notifier.py` — новый класс `NotificationService`, отправляет в WebSocket + Telegram
- Используется всеми компонентами вместо прямого `bot.send_message()`
- Методы: `send()`, `send_web_only()`, `register_ws()`, `unregister_ws()`

### REFACTOR: telegram_bot.py stripped to alert-only
- Сокращено с ~1500 строк до ~186
- Удалены: все хендлеры сообщений, команды (/status, /clear, /apps, /models, /reload, /help, /guide, /monitors, /feeds), callback кнопки (mode switch, voice toggle, monitors, feeds), streaming, voice/photo handling, interactive guide
- Осталось: `start_bot()`, `send_mood_check()`, `cb_mood()`, `_send_startup_briefing()`, scheduler/symbiont/reminders init

### FEAT: 13 новых REST endpoints в web_server.py
- POST `/api/remember` — save memory
- POST `/api/notes` — create note
- POST `/api/notes/{id}/toggle` — toggle note done
- DELETE `/api/notes/{id}` — delete note
- POST `/api/reminders` — create reminder
- DELETE `/api/reminders/{id}` — delete reminder
- GET `/api/models` — providers status with quota, capabilities, chains, routing
- POST `/api/models/reload` — hot-reload models.yaml
- GET `/api/apps` — app categories + installed apps
- POST `/api/apps/{id}/launch` — launch app
- POST `/api/monitors/{name}/toggle` — toggle monitor
- POST `/api/voice/tts` — TTS synthesis (audio/mpeg)
- POST `/api/chat/image` — image analysis via orchestrator

### FEAT: Новые фронтенд-страницы (dashboard.js)
- **Notes CRUD** — checkbox toggle, delete, inline create form
- **Reminders CRUD** — delete, inline create form с datetime-local
- **Memory** — search + save manual memory
- **Apps catalog** — grid по категориям, кнопка запуска
- **Models page** — providers status, quota bars, chains, routing table, config reload
- **Mood tracking** — emoji кнопки + история

### FEAT: Chat enhancements (chat.js)
- Image upload — file picker, preview, send via `/api/chat/image`
- TTS button — на каждом ответе бота, play via Audio API
- Notification display — inline в чате

### FEAT: Notification toasts (app.js)
- Toast container — fixed top-right
- Auto-dismiss 8s, click to dismiss
- Wired через `NexusAPI.onNotification()`

### FIX: Security review issues addressed
- XSS via marked.js → DOMPurify.sanitize() wraps all marked.parse()
- XSS in error messages → textContent instead of innerHTML
- Exception leak → generic "Internal error" to client
- CSP header → middleware in web_server.py
- Token in URL → cleaned, stored in sessionStorage
- Dead `connected` variable → removed from api.js
- 0.0.0.0 bind without auth → 127.0.0.1 fallback
- Mood score validation → 1-5 check
- Monitor status from DB → reads `monitor_configs` table

### REFACTOR: NotificationService wiring
- `symbiont/engine.py` → `self._notifier` вместо `self._bot`
- `symbiont/feeds.py` → `self._notifier` вместо `self._bot`
- `scheduler/jobs.py` → `set_notifier()`, `_send_alert()` через notifier
- `tools/reminders.py` → `_notifier` вместо `_bot`
- `main.py` — NotificationService создаётся до SymbiontEngine, проброшен во все компоненты

## Новые файлы
- `interfaces/notifier.py`

## Изменённые файлы
- `interfaces/telegram_bot.py` — stripped to alert-only
- `interfaces/web_server.py` — 13 endpoints, CSP, notifier wiring
- `main.py` — NotificationService creation/wiring, web_host logic
- `symbiont/engine.py` — notifier instead of bot
- `symbiont/feeds.py` — notifier instead of bot
- `scheduler/jobs.py` — set_notifier(), _send_alert()
- `tools/reminders.py` — _notifier, configure_reminders() updated
- `web/index.html` — new nav items (memory, apps, models), DOMPurify CDN
- `web/js/api.js` — postForm, httpDelete, onNotification, dead var cleanup
- `web/js/chat.js` — image upload, TTS button, notification display
- `web/js/dashboard.js` — 6 new section renderers (notes, reminders, memory, apps, models + symbiont enhanced)
- `web/js/app.js` — new section routing, notification toasts
- `web/css/style.css` — CRUD controls, image preview, TTS, toast notifications

## Известные проблемы / TODO
- Mood check (21:00) still sends via Telegram bot inline buttons — needs Web UI equivalent
- Voice recording logic duplicated in app.js (transcriber) + chat.js (inline mic) — could share helper
- Web UI cancel during streaming could be improved (concurrent WS reader)
