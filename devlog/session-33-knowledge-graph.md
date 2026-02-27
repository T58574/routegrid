# Session 33 — 2026-02-27 — Knowledge Graph (TASK-A4)

## Что сделано

FEAT: Knowledge graph — личный граф связей между сессиями, заметками и темами.

### Бэкенд

FEAT `memory/db.py` — таблица `entity_links(id, source_type, source_id, target_type, target_id, link_type, weight, created_at)` с UNIQUE constraint на 5 полях. Функции: `add_entity_link` (INSERT OR IGNORE), `get_graph_data`, `get_node_links`, `delete_session_links`. Все с `_db_lock`.

FEAT `memory/graph_builder.py` (новый) — сервис построения связей при завершении сессии:
- `_link_notes_to_session` — заметки созданные в таймфрейме сессии → `note_from_session`
- `_link_macros_to_session` — поиск trigger_phrase макросов в сообщениях → `macro_used_in_session`
- `_link_shared_topics` — LLM (light model через `router.select_provider(TaskType.CHAT, prefer_light=True)`) определяет общие темы → `shared_topic` рёбра

FEAT `interfaces/web_server.py`:
- Хук `asyncio.ensure_future(build_session_links(...))` в `_generate_session_name` (после rename_session)
- `GET /api/graph` → `{nodes: [{id, type, label, created_at, size}], edges: [{source, target, type, weight}]}`; size 1-10 по количеству связей; topic-узлы создаются из entity_links
- `GET /api/graph/node/{type}/{id}` → `{node, links}`; guard `int(node_id)` через try/except → 404

### Фронтенд

FEAT `web/js/graph.js` (новый) — IIFE модуль `window.NexusGraph`:
- D3 v7 force simulation (link/charge/center/collision)
- 3 типа узлов: session=circle (#4488ff), note=rect (#44cc88), topic=hexagon (#888)
- Изолированные узлы (size≤1): opacity 0.35
- Tooltip на hover, side panel на клик (с деталями и связями)
- "Открыть в чате" для session-узлов → `NexusSessions.openSession()`
- Фильтры: чекбоксы по типу + date range slider
- Кнопка "Последняя неделя" с D3 transition 600ms
- Drag, zoom/pan, resize

FEAT `web/css/style.css` — стили графа: `.graph-tab`, `.graph-filter-bar`, `.graph-side-panel`, `.graph-tooltip`, node dot индикаторы, анимации

FEAT `web/index.html` — 7-й таб "Граф" в footer-nav (SVG иконка share), `<script src="/js/graph.js">`

FEAT `web/js/app.js` — добавлен `'graph'` в sections array, `case 'graph': NexusGraph.render(content)`

## Новые файлы
- `memory/graph_builder.py`
- `web/js/graph.js`

## Изменённые файлы
- `memory/db.py` — entity_links таблица + 4 функции
- `interfaces/web_server.py` — импорты, хук, 2 эндпоинта
- `web/index.html` — таб + script tag
- `web/js/app.js` — sections + case
- `web/css/style.css` — graph CSS (append)

## Исправленные баги (QA)
- `router.chat_completion()` не существует → заменено на `router.select_provider()` + `provider.complete()`
- `_db_lock` отсутствовал в новых DB функциях → добавлен во все 4 функции + graph_builder.py
- `int(node_id)` без try/except → обёрнуто с → 404 на ValueError
