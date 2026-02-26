# Session 16 — 2026-02-26 — Web Interface

## Что сделано

FEAT: Добавлен полноценный веб-интерфейс на FastAPI + Vanilla JS. Работает параллельно с Telegram-ботом. Доступен на localhost и по LAN (с телефона).

### Backend
- FEAT: `interfaces/web_server.py` — FastAPI app с WebSocket чатом и REST API для дашборда
  - WebSocket `/ws/chat` — стриминг ответов, парсинг TOOL_MARKER, cancel support
  - 10 GET эндпоинтов для чтения данных (status, notes, reminders, feeds, monitors, alerts, habits, mood, memories)
  - 4 POST эндпоинта для действий (clear context, switch mode, toggle feed, log mood)
  - Опциональная авторизация через Bearer token / WS query param
  - Static files mount для раздачи фронтенда
- FEAT: `config.py` — добавлены `web_port` (8765) и `web_auth_token` ("")
- FEAT: `main.py` — web server запускается через `asyncio.create_task()` до Telegram bot polling

### Frontend
- FEAT: `web/index.html` — SPA shell с sidebar навигацией (5 секций)
- FEAT: `web/css/style.css` (567 строк) — полная тёмная тема, адаптив до 768px
  - Цвета: #0a0a0f body, #00f0ff cyan accent, #7b5dfa purple
  - Компоненты: чат бабблы, карточки, прогресс-бары, toggle switches, mood buttons
  - Анимации: fadeSlideUp, blink cursor, spin loader
- FEAT: `web/js/api.js` — WebSocket + REST клиент с авторизацией и auto-reconnect
- FEAT: `web/js/app.js` — SPA роутинг (hash-based), навигация, mobile sidebar
- FEAT: `web/js/chat.js` — чат с WebSocket стримингом, markdown (marked.js), tool status labels
- FEAT: `web/js/dashboard.js` — 4 секции (Status, Notes, Feeds, Symbiont) с карточками

### Integration fixes (team lead)
- FIX: `psutil.disk_usage("/")` → `"C:\\"` для Windows
- FIX: REST ответы обёрнуты в `{"notes": [...]}` формат для фронтенда
- FIX: Mode selector передаёт `force_light` в orchestrator через WebSocket
- FIX: WS error message key `"data"` → `"message"` (консистентность с фронтом)
- FIX: `#content` overflow для скролла дашборд секций (но hidden для чата)
- FIX: Mood emoji operator precedence `(MOOD_EMOJI[score] || '?')`
- FIX: Monitors endpoint возвращает `enabled` и `interval` поля
- FIX: Status endpoint возвращает `tools_count`

## Новые файлы
- `interfaces/web_server.py` (276 строк)
- `web/index.html` (40 строк)
- `web/css/style.css` (567 строк)
- `web/js/api.js` (89 строк)
- `web/js/app.js` (90 строк)
- `web/js/chat.js` (281 строк)
- `web/js/dashboard.js` (389 строк)

## Изменённые файлы
- `config.py` — +3 строки (web_port, web_auth_token)
- `main.py` — +15 строк (import, create_web_app, asyncio.create_task, cleanup)

## Конфиг
```
WEB_PORT=8765           # порт веб-сервера (опционально)
WEB_AUTH_TOKEN=          # токен авторизации (опционально, пусто = без авторизации)
```

## Зависимости
```
fastapi
uvicorn[standard]
```
(Оба уже были установлены)

## Известные проблемы / TODO (Phase 2)
- [ ] Push-уведомления через WebSocket (алерты, фиды в реальном времени)
- [ ] Загрузка изображений (vision)
- [ ] Голосовой ввод (Web Speech API)
- [ ] История чата (загрузка из conversations table)
- [ ] Inline редактирование заметок в дашборде
