# Session 17 — 2026-02-26 — Web UI Security Review & Fixes

## Что сделано

### REVIEW (3 QA-агента параллельно)
Полный review веб-интерфейса по трём направлениям:
- **qa-bugs** — баги, логические ошибки, edge cases
- **qa-security** — XSS, инъекции, auth, WebSocket безопасность
- **qa-architecture** — UX/UI, bloat, архитектурные проблемы

### CRITICAL fixes

- **FIX: XSS через marked.js** (`chat.js:256`) — LLM-ответ рендерился в innerHTML без санитизации. Добавлен DOMPurify CDN + `DOMPurify.sanitize()` после `marked.parse()`
- **FIX: XSS в ошибках** (`chat.js:286`) — innerHTML с конкатенацией строки из бэкенда. Заменено на `textContent` через createElement
- **FIX: Exception leak** (`web_server.py:87`) — `str(e)` отправлялся клиенту по WebSocket. Заменено на generic "Internal error", добавлен `exc_info=True` в лог
- **FIX: Нет CSP** (`web_server.py`) — Добавлен `Content-Security-Policy` middleware: script-src self + jsdelivr, style-src unsafe-inline, connect-src ws/wss, img-src data

### IMPORTANT fixes

- **FIX: Токен в URL** (`api.js`, `app.js`, `chat.js`) — Токен читался из `?token=...` query string, попадал в browser history/logs. Теперь: URL → sessionStorage, URL очищается через `history.replaceState()`. Добавлен `getToken()` в NexusAPI, app.js и chat.js используют его вместо повторного парсинга URL
- **FIX: `connected` мёртвый экспорт** (`api.js:87`) — Примитив `false` экспортировался как snapshot, всегда false. Удалён из экспорта, заменён на `getToken`
- **FIX: Мониторы всегда enabled** (`web_server.py:169-176`) — Хардкод `"enabled": True`. Теперь читает реальный статус из `monitor_configs` таблицы по `monitor_type`
- **FIX: Unbounded `limit`** (`web_server.py`) — `/api/feeds/items` и `/api/alerts` limit без верхней границы. Добавлено `le=100`. `/api/mood` days — `le=365`
- **FIX: Нет валидации mood score** (`web_server.py:253`) — Клиент мог отправить score: 9999. Добавлена валидация 1-5 + truncate note до 500 символов
- **FIX: Stop button залипает** (`chat.js:278-290`) — `onError()` не вызывал `_showActions()`, кнопка Stop оставалась после ошибки. Добавлен вызов `_showActions()`

### FEAT: Web UI ссылка в startup briefing

- **FEAT: Web URL в Telegram briefing** (`telegram_bot.py`) — При запуске бот отправляет кликабельные ссылки на Web UI: localhost + LAN IP
- **FIX: Определение LAN IP** — `socket.gethostbyname()` и UDP-трик возвращали VPN/виртуальные адреса (198.18.0.1). Заменено на `psutil.net_if_addrs()` с фильтрацией virtual/vpn/radmin/vethernet адаптеров, поиск 192.168.x.x или 10.x.x.x

## Изменённые файлы

| Файл | Изменения |
|------|-----------|
| `web/index.html` | +DOMPurify CDN script |
| `web/js/chat.js` | DOMPurify.sanitize() на marked output, textContent для ошибок, _showActions() в onError, getToken() вместо URL parse |
| `web/js/api.js` | Token → sessionStorage + URL cleanup, getToken(), удалён connected из экспорта |
| `web/js/app.js` | getToken() вместо URL parse в _tTranscribe |
| `interfaces/web_server.py` | CSP middleware, generic error, monitors из DB, limit bounds, mood validation, note truncate |
| `interfaces/telegram_bot.py` | Web UI URL в startup briefing, psutil-based LAN IP detection |

## Известные проблемы / TODO

- Cancel во время стриминга не работает через WebSocket (cancel_event не читается пока идёт async for) — нужен concurrent reader task
- Bloat: ~80 LOC дублирования voice recording между app.js и chat.js — можно вынести в shared helper
- Dead CSS: .progress-fill.green, .text-green — идентичны .cyan вариантам, не используются
- Dashboard: inline style.cssText дублируется 4+ раз — стоит вынести в CSS классы
