# Session 27 — 2026-02-27 — Self-correction + Tools Page

## Что сделано

### FEAT: Self-correction + retry в оркестраторе
- Агент теперь анализирует ошибки tool calls после каждого batch выполнения
- При обнаружении ошибок инжектит reflection hint в контекст: описание ошибок + рекомендации попробовать другой подход
- Имена инструментов извлекаются из текста ошибки (`"Error executing <name>: ..."`, `"Error: tool <name> timed out"`)
- Повторные ошибки одного инструмента (2+) генерируют усиленное предупреждение "попробуй ДРУГОЙ подход"
- Бюджет: максимум 3 self-correction за сессию (защита от бесконечных циклов)
- Трекер сбрасывается в начале каждого вызова `_agent_loop`
- Новые константы: `MAX_SELF_CORRECTIONS = 3`, `MAX_TOOL_RETRIES = 2`

### REFACTOR: Удалён keyword matching из Tool Registry
- Удалён `_GROUP_KEYWORDS` — тупая система поиска ключевых слов в сообщении пользователя
- Вместо неё — `_enabled_groups` set: все группы включены по умолчанию
- Пользователь управляет группами через Web UI (включить/выключить)
- Добавлен `_GROUP_DESCRIPTIONS` — русские описания для UI
- Новые методы: `set_group_enabled()`, `get_groups_info()`, `get_core_tools_info()`
- `get_openai_schema(user_message)` — параметр сохранён для обратной совместимости, но больше не используется для фильтрации

### FEAT: Страница "Инструменты" в Web UI
- Новый раздел "🛠 Инструменты" в сайдбаре (между Приложения и Модели)
- Показывает базовые инструменты (18 core tools, always-on, с бейджем "всегда активны")
- Показывает группы инструментов с тогглами enable/disable
- Каждый инструмент: название + описание
- Клик по заголовку группы — свернуть/развернуть
- Тоггл отключает группу — opacity 0.4 + API вызов
- Дизайн в стиле страницы Приложения (grid layout, dark cards)

### FEAT: API endpoints для инструментов
- `GET /api/tools` — список core tools + groups с описаниями и статусом enabled
- `POST /api/tools/groups/{group}/toggle` — включить/выключить группу

## Изменённые файлы
- `core/orchestrator.py` — self-correction система (_check_tool_errors, error tracker, correction hint injection)
- `tools/registry.py` — удалён keyword matching, добавлены group descriptions + enable/disable + info methods
- `interfaces/web_server.py` — 2 новых API endpoint (/api/tools, /api/tools/groups/toggle)
- `web/index.html` — nav item "🛠 Инструменты"
- `web/js/app.js` — "tools" в sections + switch case
- `web/js/dashboard.js` — renderTools() + return statement

## Новые файлы
Нет

## Известные проблемы / TODO
- Tool group enable/disable не персистится между рестартами (in-memory only). Можно добавить SQLite persistence если нужно.
- Self-correction hints занимают токены в контексте — при агрессивном использовании инструментов может заполнять контекст быстрее
